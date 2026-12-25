"""Layout-aware text extraction for PDF, DOCX and TXT (other formats: see their own modules).

Every format is turned into the same representation: an ordered list of
:class:`Line` objects (text + font size/bold/colour/bbox/page metadata) plus
hyperlinks, hidden-text findings and document metadata.

PDF
    PDFium (:mod:`resume.pdf`) text segments -> column detection
    (full-width bands + left/right columns) -> row merging (so
    ``Title ........ Dates`` stays one line) -> header/footer removal ->
    wrapped-line reflow and de-hyphenation.  Hidden text (white on white, render
    mode 3, fully transparent, tiny fonts, off-page, painted over) is *removed* from the lines
    and reported separately.
DOCX
    Direct, defensive XML walk (no DTD / entity resolution): body paragraphs,
    tables (layout tables are common), text boxes, headers/footers,
    hyperlinks via relationships, list bullets, heading styles.
TXT
    Encoding sniffing, underline rules -> ``rule_below``, indentation based reflow.
"""
from __future__ import annotations

import colorsys
import io
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from . import pdf
from .dates import find_date_ranges
from .errors import EmptyResume, MaliciousFile, ParseTimeout, ResumeParseError, TooManyPages
from .text_utils import BULLET_CHARS, Deadline, count_nonprintable, normalize_line
from .validate import (
    Limits,
    decode_text,
    evaluate_pdf_active_content,
    safe_read_member,
    scan_pdf_raw,
)


# --------------------------------------------------------------------------- model

@dataclass
class Line:
    text: str
    page: int = 1
    bbox: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    font_size: float = 0.0
    is_bold: bool = False
    color: int = 0
    is_bullet: bool = False
    heading_style: bool = False
    rule_below: bool = False
    numbered: bool = False          # the bullet was a list number ("1.") - may still be an entry header
    column: int = 0                 # 0 full width / unknown, 1 left, 2 right
    text_x0: float = 0.0            # x of the first text char after any bullet
    ry0: float = 0.0                # relative vertical position on the page (0..1)
    ry1: float = 0.0
    blank_before: bool = False
    source: str = "body"            # body | header | footer | table | textbox | ocr

    @property
    def is_upper(self) -> bool:
        t = self.text
        return t.isupper() and sum(1 for c in t if c.isalpha()) >= 2


@dataclass
class ExtractedDoc:
    lines: List[Line] = field(default_factory=list)
    links: List[Dict[str, Any]] = field(default_factory=list)       # {url,label,page}
    pages: int = 1
    method: str = ""
    ocr_used: bool = False
    hidden: List[Dict[str, Any]] = field(default_factory=list)       # {text,reason,page}
    warnings: List[str] = field(default_factory=list)
    flags: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    nonprintable: int = 0
    raw_chars: int = 0
    has_photo: bool = False
    encoding: str = ""


def lines_to_text(lines: List[Line]) -> str:
    out = []
    for ln in lines:
        t = ln.text.replace("\t", "  ")
        out.append(("• " + t) if ln.is_bullet else t)
    return "\n".join(out)


# --------------------------------------------------------------------------- shared helpers

_BUL_RE = re.compile(
    r"^\s*(?:[" + re.escape(BULLET_CHARS) + r"]+|[-–—*+](?=\s)|\d{1,2}[.)](?=\s+[A-Z])|[a-z][.)](?=\s+[A-Z]))\s*"
)
_PAGE_NUM_RE = re.compile(r"^(?:page\s*)?\d{1,3}(?:\s*(?:/|of)\s*\d{1,3})?$", re.I)
_RULE_LINE_RE = re.compile(r"^[\s\-=_*~#.•·▬─━═]{3,}$")
_KEEP_HYPHEN = {
    "full", "high", "low", "cross", "multi", "self", "end", "real", "open", "large", "small", "non",
    "well", "data", "state", "front", "back", "micro", "e", "x", "t", "co", "ci", "re", "pre", "post",
    "anti", "semi", "inter", "intra", "cloud", "test", "event", "user", "customer", "client", "server",
    "time", "long", "short", "hands", "first", "second", "third", "mid", "top", "up", "down", "in",
    "on", "off", "one", "two", "three", "four", "five", "ten", "cost", "fault", "ai", "ml", "api",
    "web", "mobile", "cross", "result", "goal", "detail", "problem", "decision", "fast", "quick",
    "day", "year", "month", "part", "double", "single", "peer", "team", "built", "oriented", "driven",
}


_NUM_MARK_RE = re.compile(r"^\s*(?:\d{1,2}[.)]|[a-z][.)])\s+")


def strip_bullet(text: str) -> Tuple[str, bool]:
    m = _BUL_RE.match(text)
    if m and m.end() < len(text):
        return text[m.end():], True
    return text, False


def is_numbered_marker(raw: str) -> bool:
    """True when the stripped marker was a list number ("1." / "a)") rather than a symbol bullet."""
    return bool(_NUM_MARK_RE.match(raw))


def _join_wrapped(a: str, b: str) -> str:
    """Join two physical lines of the same logical line, de-hyphenating."""
    if a.endswith("-") and len(a) >= 3 and a[-2].isalpha() and b[:1].islower():
        stem = re.split(r"[\s/(,]", a[:-1])[-1].lower()
        if stem in _KEEP_HYPHEN or len(stem) <= 1:
            return a + b
        return a[:-1] + b
    if a.endswith("-") and b[:1].islower():
        return a + b
    return a + " " + b


def _starts_lower(s: str) -> bool:
    return bool(s) and s[0].islower()


def _merge_into(a: Line, b: Line) -> None:
    a.text = _join_wrapped(a.text, b.text)
    x0 = min(a.bbox[0], b.bbox[0]); y0 = min(a.bbox[1], b.bbox[1])
    x1 = max(a.bbox[2], b.bbox[2]); y1 = max(a.bbox[3], b.bbox[3])
    a.bbox = (x0, y0, x1, y1)
    a.ry1 = max(a.ry1, b.ry1)


def _ends_sentence(s: str) -> bool:
    return bool(re.search(r"[.:;!?]\s*$", s))


def reflow_pdf_lines(lines: List[Line]) -> List[Line]:
    """Join wrapped bullet / paragraph continuation lines (geometry aware).

    * Bullets: a following non-bullet line is a continuation when it sits on the hanging indent
      (or starts lower-case) and the vertical gap is line-spacing sized.
    * Plain paragraphs are joined only when the previous line is a hyphen-wrap, or it is a *full*
      line (reaches the right edge of its column) of >= 8 words and the next one starts lower-case.
    """
    colmax: Dict[Tuple[int, int], float] = {}
    for ln in lines:
        if len(ln.text.split()) >= 5:
            k = (ln.page, ln.column)
            colmax[k] = max(colmax.get(k, 0.0), ln.bbox[2])
    out: List[Line] = []
    for ln in lines:
        if not out:
            out.append(ln)
            continue
        a = out[-1]
        joinable = (
            ln.page == a.page
            and ln.column == a.column
            and not ln.is_bullet
            and not ln.rule_below
            and "\t" not in ln.text
            and "\t" not in a.text
            and abs(ln.font_size - a.font_size) <= 0.6
            and ln.is_bold == a.is_bold
            and not a.rule_below
            and len(ln.text) > 0
        )
        if joinable:
            size = max(a.font_size, 1.0)
            gap = ln.bbox[1] - a.bbox[3]
            tight = -size * 0.3 <= gap <= size * 0.65
            hanging = ln.bbox[0] >= a.text_x0 - 3 if a.is_bullet else False
            if tight and not ln.is_upper and not a.is_upper:
                if a.is_bullet and (hanging or _starts_lower(ln.text)) and len(a.text) > 12 and (not a.numbered or _starts_lower(ln.text)):
                    _merge_into(a, ln)
                    continue
                if not a.is_bullet and _starts_lower(ln.text):
                    right = colmax.get((a.page, a.column), a.bbox[2])
                    col_w = max(right - a.bbox[0], 1.0)
                    full = a.bbox[2] >= right - 0.08 * col_w
                    hyphen_wrap = a.text.endswith("-") and len(a.text) > 3 and a.text[-2].isalpha()
                    if abs(ln.bbox[0] - a.bbox[0]) < 12 and (
                        hyphen_wrap or (full and len(a.text.split()) >= 8 and not _ends_sentence(a.text))
                    ):
                        _merge_into(a, ln)
                        continue
        out.append(ln)
    return out


_OPEN_RANGE = re.compile(r"(?i)(?:19|20)\d{2}\s*(?:[-–—]|to)(?:\s*(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?)?$")
_RANGE_TAIL = re.compile(r"(?i)(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*)?(?:(?:19|20)\d{2}|present)$")


def join_wrapped_dates(lines: List[Line]) -> List[Line]:
    """A narrow date column wraps ``Apr 2019 - Dec | 2021``: give the first row its end date back."""
    out: List[Line] = []
    for ln in lines:
        if out and ln.page == out[-1].page:
            a = out[-1]
            head, sep, rest = a.text.partition("\t")
            tail, _, other = ln.text.partition("\t")
            if _OPEN_RANGE.search(head.strip()) and _RANGE_TAIL.fullmatch(tail.strip()):
                a.text = f"{head.strip()} {tail.strip()}{sep}{rest}"
                if not other.strip():
                    continue
                ln.text = other.strip()
        out.append(ln)
    return out


def reflow_text_lines(lines: List[Line]) -> List[Line]:
    """Reflow for plain text: indentation / lower-case continuation of bullets."""
    out: List[Line] = []
    for ln in lines:
        if out:
            a = out[-1]
            cont = (
                not ln.is_bullet and not ln.blank_before and not ln.rule_below and "\t" not in ln.text
                and a.is_bullet and not a.rule_below
                and (not a.numbered or _starts_lower(ln.text))
                and (ln.text_x0 > a.bbox[0] or _starts_lower(ln.text))
                and len(a.text) > 12
            )
            if cont:
                _merge_into(a, ln)
                continue
        out.append(ln)
    return out


# --------------------------------------------------------------------------- TXT

def extract_txt(data: bytes, limits: Limits) -> ExtractedDoc:
    text, enc = decode_text(data)
    doc = ExtractedDoc(method="plain-text", encoding=enc, pages=1)
    doc.nonprintable = count_nonprintable(text)
    doc.raw_chars = len(text)
    # cut before the lines become objects, which need a hundred times the memory of a short line
    text = text[:2 * limits.max_text_chars]
    raw_lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n", 4 * limits.max_lines)[:4 * limits.max_lines]
    blank = False
    lines: List[Line] = []
    n = len(raw_lines)
    for i, raw in enumerate(raw_lines):
        stripped = raw.strip()
        if not stripped:
            blank = True
            continue
        if _RULE_LINE_RE.match(stripped) and len(stripped) >= 3:
            if lines and not blank:
                lines[-1].rule_below = True
            blank = True  # a rule behaves like a paragraph break
            continue
        indent = len(raw) - len(raw.lstrip(" \t"))
        norm = normalize_line(raw)
        if not norm:
            continue
        body, bullet = strip_bullet(norm)
        ln = Line(
            text=body.strip(),
            bbox=(float(indent), float(i), float(indent) + len(body), float(i)),
            is_bullet=bullet,
            numbered=bullet and is_numbered_marker(norm),
            text_x0=float(indent) + (2 if bullet else 0),
            blank_before=blank,
            ry0=i / max(n, 1),
            ry1=(i + 1) / max(n, 1),
        )
        if not ln.text:
            continue
        lines.append(ln)
        blank = False
    doc.lines = reflow_text_lines(lines)
    return doc


# --------------------------------------------------------------------------- PDF

def _lum(rgb: Tuple[float, float, float]) -> float:
    r, g, b = rgb
    return 0.299 * r + 0.587 * g + 0.114 * b


def _detect_gutter(items: List[pdf.Segment], W: float) -> Optional[float]:
    """Return x of a vertical gutter splitting the page into two columns, else None."""
    if len(items) < 8:
        return None
    narrow = [it for it in items if (it.x1 - it.x0) < 0.62 * W]
    if len(narrow) < 6:
        return None
    lo, hi = 0.12 * W, 0.88 * W
    # only gaps *between* content count (not the page margins)
    lo = max(lo, min(it.x0 for it in narrow) + 6)
    hi = min(hi, max(it.x1 for it in narrow) - 6)
    step = 2.0
    bins = int(W / step) + 2
    cov = [0] * bins
    for it in narrow:
        a = max(0, int(it.x0 / step))
        b = min(bins - 1, int(it.x1 / step))
        for i in range(a, b + 1):
            cov[i] += 1
    tol = max(0, int(0.06 * len(narrow)))        # tolerate a few full-width header lines
    best = None
    i = int(lo / step)
    end = int(hi / step)
    while i < end:
        if cov[i] <= tol:
            j = i
            while j < end and cov[j] <= tol:
                j += 1
            width = (j - i) * step
            if width >= 8 and (best is None or width > best[0]):
                best = (width, (i + j) / 2 * step)
            i = j
        else:
            i += 1
    if best is None:
        return None
    g = best[1]
    left = [it for it in items if it.x1 <= g + 3]
    right = [it for it in items if it.x0 >= g - 3]
    cross = [it for it in items if it.x0 < g - 3 and it.x1 > g + 3]
    n = len(items)
    if len(left) < 4 or len(right) < 4:
        return None
    if len(left) < 0.15 * n or len(right) < 0.15 * n:
        return None
    if len(cross) > 0.2 * n:
        return None
    lw = max(it.x1 for it in left) - min(it.x0 for it in left)
    rw = max(it.x1 for it in right) - min(it.x0 for it in right)
    if lw < 0.09 * W or rw < 0.09 * W:
        return None
    # date-gutter (timeline layouts) -> keep row reading order
    date_re = re.compile(r"(?:19|20)\d{2}|present|current|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec", re.I)
    for side in (left, right):
        datey = sum(1 for it in side if date_re.search(it.text) and len(it.text) < 28)
        if datey >= 0.6 * len(side):
            return None
    return g


def _rows(items: List[pdf.Segment]) -> List[List[pdf.Segment]]:
    """Group items that sit on the same visual row."""
    items = sorted(items, key=lambda it: (round((it.y0 + it.y1) / 2, 1), it.x0))
    rows: List[List[pdf.Segment]] = []
    cur: List[pdf.Segment] = []
    cy0 = cy1 = 0.0
    for it in items:
        if cur:
            ov = min(cy1, it.y1) - max(cy0, it.y0)
            mh = min(cy1 - cy0, it.y1 - it.y0)
            if mh > 0 and ov >= 0.5 * mh:
                cur.append(it)
                cy0 = min(cy0, it.y0); cy1 = max(cy1, it.y1)
                continue
            rows.append(cur)
        cur = [it]
        cy0, cy1 = it.y0, it.y1
    if cur:
        rows.append(cur)
    return rows


def _row_to_line(row: List[pdf.Segment], pno: int, W: float, H: float, column: int) -> Optional[Line]:
    row = sorted(row, key=lambda it: it.x0)
    text = ""
    prev: Optional[pdf.Segment] = None
    for it in row:
        t = it.text
        if prev is not None:
            gap = it.x0 - prev.x1
            if not (text.endswith((" ", "\t")) or t.startswith((" ", "\t"))):
                text += "\t" if gap > 1.4 * max(it.size, 1) else " "
        text += t
        prev = it
    norm = normalize_line(text)
    if not norm:
        return None
    body, bullet = strip_bullet(norm)
    if not body.strip():
        return None
    x0 = min(i.x0 for i in row); y0 = min(i.y0 for i in row)
    x1 = max(i.x1 for i in row); y1 = max(i.y1 for i in row)
    text_x0 = x0
    if bullet:
        first = row[0].text.strip()
        if len(row) > 1 and (not first or _BUL_RE.match(first + " x")) and len(first) <= 2:
            text_x0 = row[1].x0
        else:
            text_x0 = x0 + 0.9 * row[0].size
    chars: Dict[float, int] = {}
    cols: Dict[int, int] = {}
    bold = 0
    tot = 0
    for it in row:
        chars[it.size] = chars.get(it.size, 0) + it.chars
        cols[it.color] = cols.get(it.color, 0) + it.chars
        tot += it.chars
        if it.bold:
            bold += it.chars
    size = max(chars.items(), key=lambda kv: kv[1])[0]
    color = max(cols.items(), key=lambda kv: kv[1])[0]
    return Line(
        text=body.strip(), page=pno, bbox=(x0, y0, x1, y1), font_size=size,
        is_bold=bold >= 0.5 * max(tot, 1), color=color, is_bullet=bullet, column=column,
        numbered=bullet and is_numbered_marker(norm),
        text_x0=text_x0, ry0=y0 / max(H, 1), ry1=y1 / max(H, 1),
    )


_DURATION_RE = re.compile(r"(?i)^(?:\d{1,2}\s+(?:years?|yrs?|months?|mos?)[\s,]*){1,2}$")
_PLACE_RE = re.compile(r"^(?:remote|hybrid|on-?site|[^\d,|:]{2,30},\s*[^\d,|:]{2,24}(?:,\s*[^\d,|:]{2,20})?)$", re.I)


def _is_meta(text: str) -> bool:
    """A date, a duration or a place: what templates put in a narrow column beside an entry."""
    t = text.strip()
    return len(t) <= 40 and bool(_DURATION_RE.match(t) or _PLACE_RE.match(t) or find_date_ranges(t))


def _meta_column(items: List[pdf.Segment], W: float) -> Optional[float]:
    """Left edge of a right-aligned date / place column, which belongs to the rows beside it (not a second column)."""
    side = [it for it in items if it.x0 > 0.62 * W]
    meta = [it for it in side if _is_meta(it.text)]
    if len(meta) < 2 or len(meta) < 0.75 * len(side) or not any(find_date_ranges(it.text) for it in meta):
        return None
    right = max(it.x1 for it in meta)
    if sum(1 for it in meta if right - it.x1 <= 8) < 0.7 * len(meta):
        return None
    # a sidebar beside such a column is still a real second column
    if _detect_gutter([it for it in items if it not in meta], W) is not None:
        return None
    return min(it.x0 for it in meta)


def _order_with_meta(items: List[pdf.Segment], pno: int, W: float, H: float, edge: float) -> List[Line]:
    """Rows as usual, except that a date / place level with a bullet moves up to the entry header above it."""
    out: List[Line] = []
    header_end = 0                      # where the next lifted value goes: after the last header line
    bullet_x: Optional[float] = None    # indent of the bullet being read
    for row in _rows(items):
        meta = [it for it in row if it.x0 >= edge - 3 and _is_meta(it.text)]
        main = [it for it in row if it not in meta]
        first = min(main, key=lambda it: it.x0) if main else None
        if first is not None:
            if _BUL_RE.match(first.text.strip() + " x"):
                # a bold bulleted row is an entry header ("• Google ... Mountain View"), not body text
                bullet_x = None if all(it.bold for it in main if len(it.text.strip()) > 2) else first.x0
            elif bullet_x is not None and first.x0 <= bullet_x + 2:
                bullet_x = None
        in_body = bullet_x is not None
        if meta and in_body:
            for it in meta:
                ln = _row_to_line([it], pno, W, H, 0)
                if ln:
                    out.insert(header_end, ln)
                    header_end += 1
            row = main
        if row:
            ln = _row_to_line(row, pno, W, H, 0)
            if ln:
                out.append(ln)
                if not in_body:
                    header_end = len(out)
    return out


def order_page(items: List[pdf.Segment], pno: int, W: float, H: float) -> List[Line]:
    """Reading order: full-width bands on top of / between left-then-right columns."""
    if not items:
        return []
    edge = _meta_column(items, W)
    if edge is not None:
        return _order_with_meta(items, pno, W, H, edge)
    g = _detect_gutter(items, W)
    out: List[Line] = []
    if g is None:
        for row in _rows(items):
            ln = _row_to_line(row, pno, W, H, 0)
            if ln:
                out.append(ln)
        return out
    items = sorted(items, key=lambda it: (it.y0, it.x0))

    def side(it: pdf.Segment) -> int:
        if it.x0 < g - 3 and it.x1 > g + 3:
            return 0
        return 1 if it.x1 <= g + 3 else 2

    segments: List[Tuple[int, List[pdf.Segment]]] = []
    for it in items:
        kind = 0 if side(it) == 0 else 1
        if segments and segments[-1][0] == kind:
            segments[-1][1].append(it)
        else:
            segments.append((kind, [it]))
    for kind, seg in segments:
        if kind == 0:
            for row in _rows(seg):
                ln = _row_to_line(row, pno, W, H, 0)
                if ln:
                    out.append(ln)
        else:
            for col in (1, 2):
                sub = [it for it in seg if side(it) == col]
                for row in _rows(sub):
                    ln = _row_to_line(row, pno, W, H, col)
                    if ln:
                        out.append(ln)
    return out


def _mark_rules(lines: List[Line], rules: List[Tuple[float, float, float]]) -> None:
    for ln in lines:
        x0, y0, x1, y1 = ln.bbox
        for rx0, rx1, ry in rules:
            if y1 - 2 <= ry <= y1 + 8 and min(x1, rx1) - max(x0, rx0) >= 0.5 * max(x1 - x0, 1):
                ln.rule_below = True
                break


def _remove_repeated_margins(lines: List[Line], pages: int) -> List[Line]:
    """Drop page numbers and header/footer lines repeated across pages."""
    if not lines:
        return lines

    def key(t: str) -> str:
        return re.sub(r"\d+", "#", t.lower()).strip()

    margin: Dict[str, set] = {}
    for ln in lines:
        zone = "h" if ln.ry1 < 0.09 else ("f" if ln.ry0 > 0.91 else "")
        if zone:
            margin.setdefault(zone + key(ln.text), set()).add(ln.page)
    repeated = {k for k, pg in margin.items() if pages >= 2 and len(pg) >= 2 and len(pg) >= 0.5 * pages}
    out = []
    for ln in lines:
        zone = "h" if ln.ry1 < 0.09 else ("f" if ln.ry0 > 0.91 else "")
        if zone:
            if _PAGE_NUM_RE.match(ln.text.strip()):
                continue
            if (zone + key(ln.text)) in repeated and (ln.page >= 2 or zone == "f"):
                continue
        out.append(ln)
    return out


def _parse_pdf_date(s: str) -> str:
    m = re.match(r"D?:?(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?", s or "")
    if not m:
        return ""
    y, mo, d = m.group(1), m.group(2) or "01", m.group(3) or "01"
    return f"{y}-{mo}-{d}"


def _extract_links_and_lines(page: pdf.Page, pno: int, out: ExtractedDoc) -> List[Line]:
    out.raw_chars += page.raw_chars
    out.nonprintable += page.nonprintable
    out.hidden.extend({**h, "page": pno} for h in page.hidden)
    out.links.extend({**lk, "page": pno} for lk in page.links)
    lines = order_page(page.segments, pno, page.width, page.height)
    _mark_rules(lines, page.rules)
    return lines


def _has_photo(page: pdf.Page) -> bool:
    """A small, roughly square picture near the top of the first page."""
    area = page.width * page.height
    for x0, y0, x1, y1 in page.images:
        w, h = x1 - x0, y1 - y0
        if 0.008 * area < w * h < 0.22 * area and 0.55 <= (w / max(h, 1)) <= 1.5 and y0 < 0.45 * page.height:
            return True
    return False


def extract_pdf(data: bytes, limits: Limits, deadline: Deadline, ocr: bool = True) -> ExtractedDoc:
    with pdf.open_document(data) as (doc, repaired):
        n_pages = pdf.page_count(doc)
        if n_pages <= 0:
            raise ResumeParseError("PDF has no pages")
        if n_pages > limits.hard_max_pages:
            raise TooManyPages(f"PDF has {n_pages} pages; the hard limit is {limits.hard_max_pages}.")
        out = ExtractedDoc(method="pypdfium2", pages=n_pages)
        if repaired:
            out.warnings.append("pdf_repaired")

        # active content: the bytes as uploaded, then as PDFium re-serialises them
        found = scan_pdf_raw(data)
        resaved = pdf.resaved_bytes(doc)
        if resaved is None:
            out.warnings.append("active_content_scan_partial")
        else:
            found = {k: max(v, found[k]) for k, v in scan_pdf_raw(resaved).items()}
        fatal, flags = evaluate_pdf_active_content(found)
        out.flags.extend(flags)
        if fatal:
            raise MaliciousFile(fatal)
        deadline.check("pdf-scan")

        read_pages = min(n_pages, limits.max_pages)
        if n_pages > read_pages:
            out.warnings.append("truncated_pages")
            out.flags.append({
                "code": "truncated_pages", "severity": "info",
                "message": f"Only the first {read_pages} of {n_pages} pages were analysed.",
                "details": {"pages": n_pages, "analysed": read_pages},
            })
        md = pdf.metadata(doc)
        out.metadata = {
            "producer": md.get("Producer") or "", "creator": md.get("Creator") or "",
            "title": md.get("Title") or "", "author": md.get("Author") or "",
            "created": _parse_pdf_date(md.get("CreationDate") or ""),
            "modified": _parse_pdf_date(md.get("ModDate") or ""),
            "pages": n_pages,
        }

        all_lines: List[Line] = []
        page_text_chars: Dict[int, int] = {}
        pictorial: set = set()          # pages with something OCR could read
        for index in range(read_pages):
            deadline.check(f"pdf-page-{index + 1}")
            page = pdf.read_page(doc, index, deadline)
            plines = _extract_links_and_lines(page, index + 1, out)
            page_text_chars[index + 1] = sum(len(l.text) for l in plines)
            all_lines.extend(plines)
            if page.images or page.paths:
                pictorial.add(index + 1)
            if index == 0:
                out.has_photo = _has_photo(page)
            if page.truncated and "text_truncated" not in out.warnings:
                out.warnings.append("text_truncated")
            if page.ocr_text_layer and "ocr_text_layer" not in out.warnings:
                out.warnings.append("ocr_text_layer")

        # sparse -> OCR
        total_chars = sum(page_text_chars.values())
        if total_chars < 200 * max(read_pages, 1):
            sparse_pages = [p for p, c in page_text_chars.items() if c < 100 and p in pictorial]
            from . import ocr as ocr_mod          # here: ocr imports this module

            tess = ocr_mod.engine() if ocr else None
            if tess is None:
                out.warnings.append("ocr_unavailable_scanned_pdf" if ocr else "sparse_text_ocr_disabled")
            else:
                for pno in sparse_pages:
                    deadline.check(f"ocr-page-{pno}")
                    try:
                        from PIL import Image

                        png = pdf.render_png(doc, pno - 1, dpi=200)
                        ocr_lines = ocr_mod.image_lines(tess, Image.open(io.BytesIO(png)), pno, deadline)
                    except ParseTimeout:
                        raise
                    except Exception:
                        out.warnings.append("ocr_failed")
                        continue
                    if sum(len(l.text) for l in ocr_lines) > page_text_chars.get(pno, 0):
                        all_lines = [l for l in all_lines if l.page != pno] + ocr_lines
                        out.ocr_used = True
                if out.ocr_used:
                    all_lines.sort(key=lambda l: l.page)  # stable: keeps in-page order
                    out.method = "pypdfium2+ocr"
            if not all_lines:
                raise EmptyResume(
                    "No extractable text: this looks like a scanned/image-only PDF and OCR is unavailable"
                    if (not out.ocr_used) else "OCR produced no text"
                )
        if not out.ocr_used:
            all_lines = _remove_repeated_margins(all_lines, read_pages)
            all_lines = reflow_pdf_lines(join_wrapped_dates(all_lines))
        out.lines = all_lines
        if not out.lines:
            raise EmptyResume("PDF contains no visible text")
        return out


# --------------------------------------------------------------------------- DOCX

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
_PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


# the tree needs many times the memory of the text, so size, tags and attributes are all limited before it is built.  A long
# resume has some 20,000 tags and less than 1 MB of XML in a member
MAX_XML_BYTES = 8 * 1024 * 1024
MAX_XML_TAGS = 400_000
MAX_XML_ATTRS = 400_000
_ENCODING_RE = re.compile(rb"""\sencoding\s*=\s*["']([^"']*)["']""")
_ATTR_RE = re.compile(rb"""=\s*["']""")


def _xml_parser():
    from lxml import etree  # type: ignore

    return etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False,
        huge_tree=False, remove_blank_text=False, recover=False,
    )


def _plain_xml(blob: bytes) -> bytes:
    """The member as UTF-8, so that the counts below see what the parser will see.  In other encodings (UTF-7, EBCDIC) a tag need
    not contain the byte "<", and no word processor writes them."""
    refused = MaliciousFile("Document XML is not in UTF-8 or UTF-16.")
    wide = blob[:2] in (b"\xff\xfe", b"\xfe\xff")
    try:
        text = blob.decode("utf-16" if wide else "utf-8-sig").encode("utf-8")
    except UnicodeError:
        raise refused from None
    if b"\x00" in text or not text.lstrip().startswith(b"<"):
        raise refused
    if text.startswith(b"<?xml") and text[5:6].isspace():
        end = text.find(b"?>", 0, 300)
        named = _ENCODING_RE.search(text, 0, max(end, 0))
        allowed = (b"utf-16", b"utf-16le", b"utf-16be") if wide else (b"utf-8", b"us-ascii", b"ascii")
        if end < 0 or named and named.group(1).lower() not in allowed:
            raise refused
    return text


def _parse_xml(blob: bytes):
    from lxml import etree  # type: ignore

    if len(blob) > MAX_XML_BYTES:
        raise MaliciousFile("A part of the document is far larger than in any resume.")
    text = _plain_xml(blob)
    if text.count(b"<") > MAX_XML_TAGS or sum(1 for _ in _ATTR_RE.finditer(text)) > MAX_XML_ATTRS:
        raise MaliciousFile("The document has far more elements than any resume.")
    lower = text.lower()
    if b"<!doctype" in lower or b"<!entity" in lower:
        raise MaliciousFile("Document XML contains a DTD / entity declaration (no word processor writes one).")
    try:
        return etree.fromstring(blob, _xml_parser())
    except etree.XMLSyntaxError as exc:
        raise ResumeParseError(f"document XML is malformed: {str(exc)[:100]}") from exc


def _near_white_hex(val: Optional[str]) -> bool:
    if not val or len(val) != 6:
        return False
    try:
        r, g, b = int(val[0:2], 16), int(val[2:4], 16), int(val[4:6], 16)
    except ValueError:
        return False
    return min(r, g, b) >= 240


def _dark_hex(val: Optional[str]) -> bool:
    if not val or len(val) != 6:
        return False
    try:
        r, g, b = int(val[0:2], 16), int(val[2:4], 16), int(val[4:6], 16)
    except ValueError:
        return False
    return _lum((r / 255, g / 255, b / 255)) < 0.6


def _on(el, tag: str) -> bool:
    """OOXML boolean property (<w:b/> == true, w:val=0/false/off == false)."""
    node = el.find(_q(_W, tag)) if el is not None else None
    if node is None:
        return False
    v = node.get(_q(_W, "val"))
    return v is None or v.lower() not in ("0", "false", "off", "none")


class _DocxCtx:
    def __init__(self, zf: zipfile.ZipFile, limits: Limits, deadline: Deadline):
        self.zf = zf
        self.limits = limits
        self.deadline = deadline
        self.styles: Dict[str, Dict[str, Any]] = {}
        self.default_size = 11.0
        self.defaults: Dict[str, Any] = {}              # docDefaults: what every run starts from
        self.default_style: Dict[str, str] = {}         # "paragraph"/"character" -> the style of text that names none
        self.theme: Dict[str, str] = {}                 # theme colour name -> "rrggbb"
        self.hidden: List[Dict[str, Any]] = []
        self.links: List[Dict[str, Any]] = []
        self.has_photo = False
        self.nonprint = 0
        self.raw_chars = 0
        self.rels: Dict[str, str] = {}

    def load_rels(self, part: str) -> Dict[str, str]:
        d, _, f = part.rpartition("/")
        relname = f"{d}/_rels/{f}.rels" if d else f"_rels/{f}.rels"
        out: Dict[str, str] = {}
        try:
            root = _parse_xml(safe_read_member(self.zf, relname, self.limits))
        except KeyError:
            return out
        except MaliciousFile:
            raise
        except ResumeParseError:
            return out
        for rel in root:
            rid, target, mode = rel.get("Id"), rel.get("Target"), rel.get("TargetMode")
            if rid and target and (mode == "External" or "hyperlink" in (rel.get("Type") or "")):
                out[rid] = target.strip()[:2000]
        return out

    def load_theme(self) -> None:
        name = next((n for n in sorted(self.zf.namelist()) if re.match(r"word/theme/[^/]+\.xml$", n)), None)
        if name is None:
            return
        try:
            root = _parse_xml(safe_read_member(self.zf, name, self.limits))
        except MaliciousFile:
            raise
        except ResumeParseError:
            return
        for scheme in root.iter(_q(_A, "clrScheme")):
            for slot in scheme:
                if isinstance(slot.tag, str) and len(slot):
                    val = (slot[0].get("lastClr") or slot[0].get("val") or "").lower()
                    if re.fullmatch(r"[0-9a-f]{6}", val):
                        self.theme[slot.tag.rpartition("}")[2]] = val

    def load_styles(self) -> None:
        try:
            root = _parse_xml(safe_read_member(self.zf, "word/styles.xml", self.limits))
        except KeyError:
            return
        except MaliciousFile:
            raise
        except ResumeParseError:
            return
        rpr_d = root.find(f"{_q(_W, 'docDefaults')}/{_q(_W, 'rPrDefault')}/{_q(_W, 'rPr')}")
        self.defaults = _hiding(rpr_d, self.theme)
        dd = rpr_d.find(_q(_W, "sz")) if rpr_d is not None else None
        if dd is not None and dd.get(_q(_W, "val")):
            try:
                self.default_size = int(dd.get(_q(_W, "val"))) / 2
            except ValueError:
                pass
        for st in root.findall(_q(_W, "style")):
            sid = st.get(_q(_W, "styleId")) or ""
            name_el = st.find(_q(_W, "name"))
            name = (name_el.get(_q(_W, "val")) if name_el is not None else "") or sid
            rpr = st.find(_q(_W, "rPr"))
            size = None
            if rpr is not None and rpr.find(_q(_W, "sz")) is not None:
                try:
                    size = int(rpr.find(_q(_W, "sz")).get(_q(_W, "val"))) / 2
                except (TypeError, ValueError):
                    size = None
            ppr_s = st.find(_q(_W, "pPr"))
            numbered = (ppr_s is not None and ppr_s.find(_q(_W, "numPr")) is not None) or bool(
                re.match(r"list\s+(?:bullet|number|paragraph|continue)", name.lower()))
            based = st.find(_q(_W, "basedOn"))
            if (st.get(_q(_W, "default")) or "").lower() in ("1", "true", "on"):
                self.default_style[st.get(_q(_W, "type")) or "paragraph"] = sid
            own = _hiding(rpr, self.theme)
            shd = ppr_s.find(_q(_W, "shd")) if ppr_s is not None else None
            if shd is not None:
                own["behind"] = _fill(shd, self.theme)
            self.styles[sid] = {
                "own": own, "based": based.get(_q(_W, "val")) if based is not None else None,
                "name": name, "size": size, "bold": _on(rpr, "b") if rpr is not None else False, "numbered": numbered,
                "heading": bool(re.match(r"(heading\s*\d|title|subtitle)", name.lower())) or sid.lower().startswith(("heading", "title")),
            }


#: w:themeColor / w:themeFill value -> the slot of the colour scheme in theme1.xml
_THEME_SLOTS = {
    "dark1": "dk1", "text1": "dk1", "light1": "lt1", "background1": "lt1", "dark2": "dk2", "text2": "dk2", "light2": "lt2",
    "background2": "lt2", "hyperlink": "hlink", "followedhyperlink": "folHlink", **{f"accent{i}": f"accent{i}" for i in range(1, 7)},
}
_THEME_FALLBACK = {"lt1": "ffffff", "lt2": "ffffff", "dk1": "000000"}          # for a file without a theme part
_HIGHLIGHTS = {
    "black": "000000", "blue": "0000ff", "cyan": "00ffff", "green": "00ff00", "magenta": "ff00ff", "red": "ff0000", "yellow": "ffff00",
    "white": "ffffff", "darkblue": "000080", "darkcyan": "008080", "darkgreen": "008000", "darkmagenta": "800080",
    "darkred": "800000", "darkyellow": "808000", "darkgray": "808080", "lightgray": "c0c0c0",
}
_MS = "http://schemas.microsoft.com/office/"
#: namespaces that every current word processor shows; for any other it shows the fallback, so the choice is text nobody sees.
#: the prefix in ``Requires`` is only a name that the file chooses, so it is the namespace behind it that counts
_KNOWN_CHOICES = {"urn:schemas-microsoft-com:vml"} | {_MS + tail for tail in (
    *(f"word/2010/{n}" for n in ("wordprocessingShape", "wordprocessingGroup", "wordprocessingCanvas", "wordprocessingInk",
                                 "wordml", "wordprocessingDrawing")),
    "word/2012/wordml", "word/2012/wordprocessingDrawing", "word/2018/wordml", "word/2018/wordml/cex",
    "word/2016/wordml/cid", "word/2015/wordml/symex", "drawing/2010/main", "drawing/2014/chartex", "drawing/2015/9/8/chartex",
    "drawing/2016/ink", "drawing/2017/model3d", "powerpoint/2010/main")}


def _drop_unseen_choices(root, ctx: "_DocxCtx") -> None:
    for alt in list(root.iter(_q(_MC, "AlternateContent"))):
        shown = False
        for choice in alt.findall(_q(_MC, "Choice")):
            needs = (choice.get("Requires") or "").split()
            if shown or not needs or not all(choice.nsmap.get(prefix) in _KNOWN_CHOICES for prefix in needs):
                if text := "".join(t.text or "" for t in choice.iter(_q(_W, "t"))).strip():
                    ctx.hidden.append({"text": text, "reason": "hidden_run", "page": 1})
                alt.remove(choice)
            else:
                shown = True
        if not shown and (fallback := alt.find(_q(_MC, "Fallback"))) is not None:
            fallback.tag = _q(_MC, "Choice")                  # this is what the reader sees


def _colour(el, theme: Dict[str, str], attr: str, themed: str, tint: str, shade: str) -> Optional[str]:
    """The "rrggbb" a reader sees; None for "automatic" or nothing.  A theme colour wins over the value written beside it."""
    name = (el.get(_q(_W, themed)) or "").lower()
    base = None
    if slot := _THEME_SLOTS.get(name):
        base = theme.get(slot) or _THEME_FALLBACK.get(slot)
    if base is None:
        val = (el.get(_q(_W, attr)) or "").lower().replace("#", "")
        return val if re.fullmatch(r"[0-9a-f]{6}", val) else None
    hue, light, sat = colorsys.rgb_to_hls(*(int(base[i:i + 2], 16) / 255 for i in (0, 2, 4)))
    for key, towards_white in ((tint, True), (shade, False)):
        try:
            k = min(max(int(el.get(_q(_W, key)) or "ff", 16) / 255, 0.0), 1.0)
        except ValueError:
            continue
        light = light * k + (1 - k if towards_white else 0.0)
    return "".join(f"{round(c * 255):02x}" for c in colorsys.hls_to_rgb(hue, light, sat))


def _fill(shd, theme: Dict[str, str]) -> Optional[str]:
    if (shd.get(_q(_W, "val")) or "") == "solid":                        # a solid pattern paints its foreground colour
        return _colour(shd, theme, "color", "themeColor", "themeTint", "themeShade")
    return _colour(shd, theme, "fill", "themeFill", "themeFillTint", "themeFillShade")


def _unreadable(colour: str, behind: str) -> bool:
    """Near-white on anything light, or (nearly) the very colour of what is behind it."""
    if _near_white_hex(colour) and not _dark_hex(behind):
        return True
    return all(abs(int(colour[i:i + 2], 16) - int(behind[i:i + 2], 16)) <= 28 for i in (0, 2, 4))


def _hiding(rpr, theme: Dict[str, str]) -> Dict[str, Any]:
    """What these properties say about being visible. A property that is not mentioned is left out, so that a style below can decide."""
    out: Dict[str, Any] = {}
    if rpr is None:
        return out
    if any(rpr.find(_q(_W, t)) is not None for t in ("vanish", "webHidden")):
        out["vanish"] = _on(rpr, "vanish") or _on(rpr, "webHidden")
    col, shd, sz, mark = (rpr.find(_q(_W, t)) for t in ("color", "shd", "sz", "highlight"))
    if col is not None:
        out["colour"] = _colour(col, theme, "val", "themeColor", "themeTint", "themeShade")
    if shd is not None:
        out["shade"] = _fill(shd, theme)
    if mark is not None:
        out["mark"] = _HIGHLIGHTS.get((mark.get(_q(_W, "val")) or "").lower())
    if sz is not None and (sz.get(_q(_W, "val")) or "").isdecimal():
        out["tiny"] = int(sz.get(_q(_W, "val"))) < 6                 # half points
    return out


def _style_hiding(ctx: "_DocxCtx", sid: Optional[str]) -> Dict[str, Any]:
    """A style with everything it is based on."""
    chain = []
    while sid in ctx.styles and len(chain) < 12:
        chain.append(ctx.styles[sid]["own"])
        sid = ctx.styles[sid]["based"]
    return {k: v for own in reversed(chain) for k, v in own.items()}


def _run_visible_props(r, ctx: _DocxCtx, behind: Optional[str], para_style: str = "") -> Tuple[bool, Optional[float], bool]:
    """Return (hidden?, size, bold) for a run."""
    rpr = r.find(_q(_W, "rPr"))
    rstyle = rpr.find(_q(_W, "rStyle")) if rpr is not None else None
    named = rstyle.get(_q(_W, "val")) if rstyle is not None else None
    para = _style_hiding(ctx, para_style if para_style in ctx.styles else ctx.default_style.get("paragraph"))
    look = {**ctx.defaults, **para, **_style_hiding(ctx, named if named in ctx.styles else ctx.default_style.get("character")),
            **_hiding(rpr, ctx.theme)}
    under = look.get("mark") or look.get("shade") or behind or para.get("behind") or "ffffff"
    hidden = bool(look.get("vanish") or look.get("tiny") or look.get("colour") and _unreadable(look["colour"], under))
    size = None
    bold = False
    if rpr is not None:
        sz = rpr.find(_q(_W, "sz"))
        if sz is not None:
            try:
                size = int(sz.get(_q(_W, "val"))) / 2
            except (TypeError, ValueError):
                size = None
        bold = _on(rpr, "b")
    return hidden, size, bold


def _iter_runs(p):
    """Yield run-like elements in order, skipping text boxes and mc:Fallback."""
    stack = list(reversed(list(p)))
    while stack:
        el = stack.pop()
        tag = el.tag
        if tag in (_q(_MC, "Fallback"), _q(_W, "txbxContent"), _q(_W, "del"), _q(_W, "pPr")):
            continue
        if tag == _q(_W, "r"):
            yield el
            continue
        if isinstance(tag, str) and tag.startswith("{"):
            stack.extend(reversed(list(el)))


def _para_lines(p, ctx: _DocxCtx, source: str, rels: Dict[str, str], behind: Optional[str] = None) -> List[Line]:
    ppr = p.find(_q(_W, "pPr"))
    style_id = ""
    bullet = False
    if ppr is not None:
        ps = ppr.find(_q(_W, "pStyle"))
        if ps is not None:
            style_id = ps.get(_q(_W, "val")) or ""
        bullet = ppr.find(_q(_W, "numPr")) is not None
        shd = ppr.find(_q(_W, "shd"))
        if shd is not None:
            behind = _fill(shd, ctx.theme) or behind
    style = ctx.styles.get(style_id, {})
    if style.get("numbered") and (ppr is None or ppr.find(_q(_W, "numPr")) is None) and "continue" not in (style.get("name") or "").lower():
        bullet = True

    # hyperlinks (w:hyperlink r:id / anchor fields)
    for h in p.iter(_q(_W, "hyperlink")):
        rid = h.get(_q(_R, "id"))
        if rid and rid in rels and len(ctx.links) < 500:
            label = "".join(t.text or "" for t in h.iter(_q(_W, "t")))[:120]
            ctx.links.append({"url": rels[rid], "label": label.strip(), "page": 1})
    for it in p.iter(_q(_W, "instrText")):
        m = re.search(r'HYPERLINK\s+"([^"]+)"', it.text or "")
        if m:
            ctx.links.append({"url": m.group(1), "label": "", "page": 1})
    for fs in p.iter(_q(_W, "fldSimple")):
        m = re.search(r'HYPERLINK\s+"([^"]+)"', fs.get(_q(_W, "instr")) or "")
        if m:
            ctx.links.append({"url": m.group(1), "label": "", "page": 1})

    segs: List[List[Tuple[str, Optional[float], bool]]] = [[]]
    for r in _iter_runs(p):
        hidden, size, bold = _run_visible_props(r, ctx, behind, style_id)
        text_parts: List[str] = []
        for child in r:
            t = child.tag
            if t == _q(_W, "t"):
                text_parts.append(child.text or "")
            elif t == _q(_W, "tab"):
                text_parts.append("\t")
            elif t == _q(_W, "noBreakHyphen"):
                text_parts.append("-")
            elif t == _q(_W, "sym"):
                text_parts.append("•")
            elif t in (_q(_W, "br"), _q(_W, "cr")):
                if child.get(_q(_W, "type")) in (None, "textWrapping"):
                    text_parts.append("\n")
            elif t == _q(_W, "drawing") or t == _q(_W, "pict"):
                if source == "body":
                    for ext in child.iter(_q(_WP, "extent")):
                        try:
                            cx, cy = int(ext.get("cx")), int(ext.get("cy"))
                        except (TypeError, ValueError):
                            continue
                        if 365760 <= cx <= 2377440 and 365760 <= cy <= 2377440 and 0.6 <= cx / cy <= 1.6 and child.find(f".//{_q(_PIC, 'pic')}") is not None:
                            ctx.has_photo = True
        txt = "".join(text_parts)
        ctx.raw_chars += len(txt)
        ctx.nonprint += count_nonprintable(txt)
        if hidden:
            if txt.strip():
                ctx.hidden.append({"text": txt.strip(), "reason": "hidden_run", "page": 1})
            continue
        for k, piece in enumerate(txt.split("\n")):
            if k > 0:
                segs.append([])
            if piece:
                segs[-1].append((piece, size, bold))

    out: List[Line] = []
    for seg in segs:
        text = "".join(s for s, _, _ in seg)
        norm = normalize_line(text)
        if not norm:
            continue
        body, b2 = strip_bullet(norm)
        if not body.strip():
            continue
        sizes = [s for _, s, _ in seg if s]
        size = max(sizes) if sizes else (style.get("size") or ctx.default_size)
        vis = [(len(s.strip()), bd) for s, _, bd in seg if s.strip()]
        tot = sum(n for n, _ in vis) or 1
        bold = (sum(n for n, bd in vis if bd) >= 0.7 * tot) or bool(style.get("bold") and not vis == [])
        out.append(Line(
            text=body.strip(), font_size=float(size), is_bold=bool(bold),
            is_bullet=bullet or b2, heading_style=bool(style.get("heading")), source=source,
            numbered=(not bullet) and b2 and is_numbered_marker(norm),
        ))
    # text boxes anchored in this paragraph
    for tb in _top_level_textboxes(p):
        for sub in tb:
            if sub.tag == _q(_W, "p"):
                for ln in _para_lines(sub, ctx, "textbox", rels):
                    out.append(ln)
            elif sub.tag == _q(_W, "tbl"):
                out.extend(_table_lines(sub, ctx, "textbox", rels))
    return out


def _top_level_textboxes(p) -> list:
    found = []
    stack = list(p)[::-1]              # taken from the end, so that a long list is not copied for every element
    while stack:
        el = stack.pop()
        tag = el.tag
        if tag == _q(_MC, "Fallback"):
            continue
        if tag == _q(_W, "txbxContent"):
            found.append(el)
            continue
        if isinstance(tag, str):
            stack.extend(list(el)[::-1])
    return found


def _table_lines(tbl, ctx: _DocxCtx, source: str, rels: Dict[str, str], behind: Optional[str] = None) -> List[Line]:
    out: List[Line] = []
    shd = tbl.find(f"{_q(_W, 'tblPr')}/{_q(_W, 'shd')}")
    if shd is not None:
        behind = _fill(shd, ctx.theme) or behind
    for tr in tbl.findall(_q(_W, "tr")):
        cells = tr.findall(_q(_W, "tc"))
        cell_lines: List[List[Line]] = []
        for tc in cells:
            shd = tc.find(f"{_q(_W, 'tcPr')}/{_q(_W, 'shd')}")
            cell = _fill(shd, ctx.theme) if shd is not None else None
            cell_lines.append(_block_lines(tc, ctx, "table", rels, cell or behind))
        non_empty = [c for c in cell_lines if c]
        if 2 <= len(non_empty) <= 4 and all(len(c) == 1 and not c[0].is_bullet for c in non_empty):
            joined = "\t".join(c[0].text for c in non_empty)
            base = non_empty[0][0]
            out.append(Line(text=joined, font_size=base.font_size, is_bold=base.is_bold,
                            heading_style=base.heading_style, source="table"))
        else:
            for c in non_empty:
                out.extend(c)
    return out


def _block_lines(container, ctx: _DocxCtx, source: str, rels: Dict[str, str], behind: Optional[str] = None) -> List[Line]:
    out: List[Line] = []
    for child in container:
        tag = child.tag
        if tag == _q(_W, "p"):
            out.extend(_para_lines(child, ctx, source, rels, behind))
        elif tag == _q(_W, "tbl"):
            out.extend(_table_lines(child, ctx, source, rels, behind))
        elif tag == _q(_W, "sdt"):
            content = child.find(_q(_W, "sdtContent"))
            if content is not None:
                out.extend(_block_lines(content, ctx, source, rels, behind))
        elif tag == _q(_MC, "AlternateContent"):
            choice = child.find(_q(_MC, "Choice"))
            if choice is not None:
                out.extend(_block_lines(choice, ctx, source, rels, behind))
    return out


def _refuse_active_content(zf: zipfile.ZipFile, limits: Limits) -> None:
    """A recruiter opens this file in Word. Programs, embedded objects and templates that Word would load from elsewhere have no place in it."""
    if any(re.search(r"vbaproject|vbadata|activex|embeddings/|\.bin$", n, re.I) for n in zf.namelist()):
        raise MaliciousFile("The document contains macros or embedded objects. Save it as a plain document or as PDF.")
    # Word follows the relationships of whichever part it opens, under any name, so every one of them is read
    for name in zf.namelist():
        if not name.lower().endswith(".rels"):
            continue
        for rel in _parse_xml(safe_read_member(zf, name, limits)):
            if (rel.get("TargetMode") or "").lower() == "external" and re.search(r"attachedTemplate|oleObject|frame|subDocument", rel.get("Type") or "", re.I):
                raise MaliciousFile("The document loads parts from another place. Save it as a plain document or as PDF.")


def extract_docx(data: bytes, limits: Limits, deadline: Deadline) -> ExtractedDoc:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, NotImplementedError, OSError, EOFError) as exc:
        raise ResumeParseError(f"corrupt DOCX: {exc}") from exc
    with zf:
        _refuse_active_content(zf, limits)
        ctx = _DocxCtx(zf, limits, deadline)
        ctx.load_theme()
        ctx.load_styles()
        deadline.check("docx-styles")
        try:
            body_root = _parse_xml(safe_read_member(zf, "word/document.xml", limits))
        except KeyError as exc:
            raise ResumeParseError("DOCX has no word/document.xml") from exc
        rels = ctx.load_rels("word/document.xml")
        _drop_unseen_choices(body_root, ctx)
        body = body_root.find(_q(_W, "body"))
        if body is None:
            raise ResumeParseError("DOCX has no body")
        body_lines = _block_lines(body, ctx, "body", rels)
        deadline.check("docx-body")

        header_lines: List[Line] = []
        footer_lines: List[Line] = []
        names = sorted(n for n in zf.namelist() if re.match(r"word/(header|footer)\d*\.xml$", n))[:20]
        seen_hf: set = set()
        for n in names[:12]:
            try:
                root = _parse_xml(safe_read_member(zf, n, limits))
            except MaliciousFile:
                raise
            except (KeyError, ResumeParseError):
                continue
            hrels = ctx.load_rels(n)
            _drop_unseen_choices(root, ctx)
            is_header = "/header" in n
            for ln in _block_lines(root, ctx, "header" if is_header else "footer", hrels):
                k = ln.text.strip().lower()
                if k in seen_hf:
                    continue
                seen_hf.add(k)
                if is_header:
                    ln.source = "header"
                    header_lines.append(ln)
                elif re.search(r"@|https?://|www\.|linkedin|github|\+?\d[\d\s().-]{8,}", ln.text):
                    ln.source = "footer"
                    footer_lines.append(ln)
        # drop pure page-number lines
        header_lines = [l for l in header_lines if not _PAGE_NUM_RE.match(l.text)]
        out = ExtractedDoc(method="docx-xml", pages=1)
        out.lines = header_lines + body_lines + footer_lines
        n = max(len(out.lines), 1)
        for i, ln in enumerate(out.lines):
            ln.ry0 = i / n
            ln.ry1 = (i + 1) / n
            ln.bbox = (0.0, float(i), 0.0, float(i))
        # reflow: bullets in docx that start lowercase continuing previous? not needed
        out.links = ctx.links
        out.hidden = ctx.hidden
        out.has_photo = ctx.has_photo
        out.nonprintable = ctx.nonprint
        out.raw_chars = ctx.raw_chars
        # core properties
        try:
            core = _parse_xml(safe_read_member(zf, "docProps/core.xml", limits))
            def g(tag: str) -> str:
                for el in core.iter():
                    if isinstance(el.tag, str) and el.tag.endswith("}" + tag):
                        return (el.text or "").strip()
                return ""
            out.metadata = {
                "creator": g("creator"), "last_modified_by": g("lastModifiedBy"),
                "created": g("created")[:10], "modified": g("modified")[:10], "producer": "",
            }
        except Exception:
            out.metadata = {}
        try:
            app = safe_read_member(zf, "docProps/app.xml", limits).decode("utf-8", "ignore")
            m = re.search(r"<Application>([^<]{1,80})</Application>", app)
            if m:
                out.metadata["producer"] = m.group(1)
        except Exception:
            pass
        if not out.lines:
            raise EmptyResume("DOCX contains no visible text")
        return out
