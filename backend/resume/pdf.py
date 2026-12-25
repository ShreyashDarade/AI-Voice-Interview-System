"""Low-level PDF reading on PDFium (``pypdfium2``).

Turns one page into styled text segments, hidden-text findings, horizontal rules, image boxes and URI links, all in *display* coordinates: origin at
the top left of the visible page, ``y`` growing downwards, ``/Rotate`` applied.

PDFium is not thread-safe, so every call into it happens under :data:`LOCK`.
"""
from __future__ import annotations

import ctypes
import io
import math
import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Tuple

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from .errors import MaliciousFile, EncryptedFile, ResumeParseError
from .text_utils import Deadline, count_nonprintable

LOCK = threading.RLock()

Box = Tuple[float, float, float, float]

_MAX_CHARS_PER_PAGE = 200_000
_MAX_OBJECTS_PER_PAGE = 20_000
_MAX_LINKS_PER_PAGE = 200
_MAX_FORM_DEPTH = 8
_MAX_RENDER_PX = 5_000
_FORCE_BOLD = 1 << 18                       # font descriptor flag "ForceBold"
_BOLD_NAMES = ("bold", "black", "heavy", "semibold", "demi")
_FILLING_MODES = (0, 2, 4, 6)               # text render modes that paint the glyph interior
_STROKING_MODES = (1, 5)
_BACKDROP_SCALE = 1.5                        # ~108 dpi is enough to see what is on the page where a word should be
_FLAT = 20                                   # of 255: a box that varies no more than this has nothing written in it
_DARK_LEVEL = 0.85 * 255
_CATALOG_RE = re.compile(rb"/Type\s{0,8}/Catalog(?![A-Za-z0-9])")
_OBJECT_RE = re.compile(rb"(?<!\d)(\d{1,10})\s{1,8}(\d{1,5})\s{1,8}obj(?![A-Za-z])")


# --------------------------------------------------------------------------- results

@dataclass
class Segment:
    """A run of visible text on one baseline, without a wide internal gap."""

    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    size: float
    bold: bool
    color: int          # 0xRRGGBB
    chars: int          # non-space characters


@dataclass
class Page:
    width: float
    height: float
    segments: List[Segment] = field(default_factory=list)
    hidden: List[Dict[str, str]] = field(default_factory=list)      # {text, reason}
    rules: List[Tuple[float, float, float]] = field(default_factory=list)   # (x0, x1, y)
    images: List[Box] = field(default_factory=list)
    links: List[Dict[str, str]] = field(default_factory=list)       # {url, label}
    raw_chars: int = 0
    nonprintable: int = 0
    paths: int = 0
    ocr_text_layer: bool = False
    truncated: bool = False
    shaded: bool = False                                            # has a shading, which paints like a path or a picture


# --------------------------------------------------------------------------- document

def _with_recovered_trailer(data: bytes) -> Optional[bytes]:
    """A cut-off upload has lost its trailer: point a new one at the last document catalog."""
    catalog = None
    for catalog in _CATALOG_RE.finditer(data):
        pass
    if catalog is None:
        return None
    headers = _OBJECT_RE.findall(data, max(0, catalog.start() - 4096), catalog.start())
    if not headers:
        return None
    number, generation = headers[-1]
    return data + b"\ntrailer\n<< /Root %s %s R >>\n%%%%EOF\n" % (number, generation)


def _load(data: bytes) -> Tuple[Any, bool]:
    try:
        return pdfium.PdfDocument(data), False
    except pdfium.PdfiumError as exc:
        code = getattr(exc, "err_code", None)
        if code in (raw.FPDF_ERR_PASSWORD, raw.FPDF_ERR_SECURITY):
            raise EncryptedFile("PDF is password protected; remove the password and upload again.") from exc
        repaired = _with_recovered_trailer(data) if code == raw.FPDF_ERR_FORMAT else None
        if repaired is not None:
            try:
                return pdfium.PdfDocument(repaired), True
            except pdfium.PdfiumError:
                pass
        raise ResumeParseError(f"PDF could not be opened: {str(exc)[:120]}") from exc


@contextmanager
def open_document(data: bytes) -> Iterator[Tuple[Any, bool]]:
    """Yield ``(document, was_repaired)``, holding :data:`LOCK` only around PDFium calls."""
    with LOCK:
        doc, repaired = _load(data)
    try:
        yield doc, repaired
    finally:
        with LOCK:
            doc.close()


def page_count(doc: Any) -> int:
    with LOCK:
        return len(doc)


def metadata(doc: Any) -> Dict[str, str]:
    with LOCK:
        return doc.get_metadata_dict()


def resaved_bytes(doc: Any) -> Optional[bytes]:
    """The document re-serialised by PDFium: object streams unpacked, encryption removed and
    names written canonically, so a byte scan sees what a viewer would execute."""
    buf = io.BytesIO()
    with LOCK:
        try:
            doc.save(buf, flags=raw.FPDF_NO_INCREMENTAL | raw.FPDF_REMOVE_SECURITY)
        except pdfium.PdfiumError:
            return None
    return buf.getvalue()


def render_png(doc: Any, index: int, dpi: int = 200) -> bytes:
    """Rasterise one page (used for OCR); the longest side is capped to bound memory."""
    with LOCK:
        page = doc[index]
        try:
            width, height = page.get_size()
            scale = min(dpi / 72.0, _MAX_RENDER_PX / max(width, height, 1.0))
            bitmap = page.render(scale=scale)
            image = bitmap.to_pil().copy()
            bitmap.close()
        finally:
            page.close()
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


# --------------------------------------------------------------------------- geometry

MAX_PAGE_POINTS = 14_400.0           # 200 inches, the largest page that the PDF format describes


class _View:
    """Maps PDF user space to display coordinates for one page."""

    def __init__(self, page: Any):
        self.width, self.height = (float(v) for v in page.get_size())
        if not (1 <= self.width <= MAX_PAGE_POINTS and 1 <= self.height <= MAX_PAGE_POINTS):
            raise MaliciousFile("A page of this PDF has an impossible size.")
        self.left, self.bottom, self.right, self.top = (float(v) for v in page.get_bbox())
        self.rotation = page.get_rotation() % 360

    def point(self, x: float, y: float) -> Tuple[float, float]:
        if self.rotation == 90:
            return y - self.bottom, x - self.left
        if self.rotation == 180:
            return self.right - x, y - self.bottom
        if self.rotation == 270:
            return self.top - y, self.right - x
        return x - self.left, self.top - y

    def vector(self, dx: float, dy: float) -> Tuple[float, float]:
        if self.rotation == 90:
            return dy, dx
        if self.rotation == 180:
            return -dx, dy
        if self.rotation == 270:
            return -dy, -dx
        return dx, -dy


def _bounds(points: List[Tuple[float, float]]) -> Box:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


# --------------------------------------------------------------------------- text

@dataclass
class _Style:
    size: float
    bold: bool
    color: int
    alpha: int
    mode: int
    ux: float           # unit vector of the writing direction, display space
    uy: float
    ascent: float
    descent: float


def _rgba(getter: Any, obj: Any) -> Tuple[int, int]:
    r, g, b, a = (ctypes.c_uint() for _ in range(4))
    if not getter(obj, r, g, b, a):
        return 0, 255
    return (r.value << 16) | (g.value << 8) | b.value, a.value


def _style(textpage: Any, index: int, obj: Any, view: _View) -> _Style:
    matrix = raw.FS_MATRIX()
    if not raw.FPDFText_GetMatrix(textpage, index, matrix):
        matrix = raw.FS_MATRIX(1, 0, 0, 1, 0, 0)
    size = abs(raw.FPDFText_GetFontSize(textpage, index)) * (math.hypot(matrix.c, matrix.d) or 1.0)
    dx, dy = view.vector(matrix.a, matrix.b)
    norm = math.hypot(dx, dy)
    ux, uy = (dx / norm, dy / norm) if norm else (1.0, 0.0)

    name_buf = ctypes.create_string_buffer(256)
    flags = ctypes.c_int()
    raw.FPDFText_GetFontInfo(textpage, index, name_buf, len(name_buf), flags)
    name = name_buf.value.decode("utf-8", "replace").lower()
    bold = (
        any(k in name for k in _BOLD_NAMES)
        or bool(flags.value & _FORCE_BOLD)
        or raw.FPDFText_GetFontWeight(textpage, index) >= 600
    )

    mode = raw.FPDFTextObj_GetTextRenderMode(obj)
    getter = raw.FPDFPageObj_GetStrokeColor if mode in _STROKING_MODES else raw.FPDFPageObj_GetFillColor
    color, alpha = _rgba(getter, obj)

    ascent, descent = 0.9, 0.22
    font = raw.FPDFTextObj_GetFont(obj)
    if font:
        up, down = ctypes.c_float(), ctypes.c_float()
        if raw.FPDFFont_GetAscent(font, 1.0, up) and 0.3 < up.value < 2.0:
            ascent = min(max(up.value, 0.7), 1.1)
        if raw.FPDFFont_GetDescent(font, 1.0, down) and 0.0 < -down.value < 1.0:
            descent = min(max(-down.value, 0.18), 0.32)
    return _Style(size, bold, color, alpha, mode, ux, uy, ascent, descent)


class _Run:
    """Accumulates consecutive glyphs that share a baseline."""

    def __init__(self, style: _Style, baseline: float):
        self.ux, self.uy = style.ux, style.uy
        self.baseline = baseline
        self.size = style.size
        self.end = -math.inf
        self.start = math.inf
        self.parts: List[str] = []
        self.box: Optional[Box] = None
        self.sizes: Dict[float, int] = {}
        self.colors: Dict[int, int] = {}
        self.bold_chars = 0
        self.total = 0

    def accepts(self, style: _Style, start: float, baseline: float) -> bool:
        if style.ux * self.ux + style.uy * self.uy < 0.98:
            return False
        ref = max(self.size, style.size, 1.0)
        if abs(baseline - self.baseline) > 0.5 * ref:        # keeps super/subscripts attached
            return False
        return -0.8 * ref <= start - self.end <= 0.8 * ref

    def add(self, ch: str, style: _Style, start: float, end: float, box: Box, spaced: bool) -> None:
        if self.parts and not self.parts[-1].endswith(" ") and not ch.isspace():
            if spaced or start - self.end > 0.15 * max(style.size, 1.0):
                self.parts.append(" ")
        self.parts.append(ch)
        self.start = min(self.start, start)
        self.end = max(self.end, end)
        self.size = max(self.size, style.size)
        if ch.isspace():
            return
        if self.box is None:
            self.box = box
        else:
            b = self.box
            self.box = (min(b[0], box[0]), min(b[1], box[1]), max(b[2], box[2]), max(b[3], box[3]))
        key = round(style.size, 1)
        self.sizes[key] = self.sizes.get(key, 0) + 1
        self.colors[style.color] = self.colors.get(style.color, 0) + 1
        self.total += 1
        self.bold_chars += style.bold

    def segment(self) -> Optional[Segment]:
        if not self.total or self.box is None:
            return None
        return Segment(
            *self.box,
            text="".join(self.parts).strip(),
            size=max(self.sizes.items(), key=lambda kv: kv[1])[0],
            bold=self.bold_chars >= 0.6 * self.total,
            color=max(self.colors.items(), key=lambda kv: kv[1])[0],
            chars=self.total,
        )


def _near_white(color: int) -> bool:
    return min((color >> 16) & 255, (color >> 8) & 255, color & 255) >= 215


class _Backdrop:
    """What the reader sees where text should be.  The page is rendered once and only when needed, so gradients, patterns,
    images and drawing order are all taken into account."""

    def __init__(self, page: Any):
        self._page = page
        self._image: Any = None
        self._grey: Any = None

    def _crop(self, box: Box, inset: float = 0.0, grey: bool = False) -> Any:
        if self._image is None:
            width, height = self._page.get_size()
            self._scale = min(_BACKDROP_SCALE, _MAX_RENDER_PX / max(width, height, 1.0))
            bitmap = self._page.render(scale=self._scale)
            self._image = bitmap.to_pil().convert("RGB")
            bitmap.close()
        if grey and self._grey is None:
            self._grey = self._image.convert("L")
        image = self._grey if grey else self._image
        s, dx, dy = self._scale, (box[2] - box[0]) * inset, (box[3] - box[1]) * inset
        x0, y0 = max(int((box[0] + dx) * s), 0), max(int((box[1] + dy) * s), 0)
        x1, y1 = min(math.ceil((box[2] - dx) * s), image.width), min(math.ceil((box[3] - dy) * s), image.height)
        return image.crop((x0, y0, x1, y1)) if x1 > x0 and y1 > y0 else None

    def is_dark(self, box: Box) -> bool:
        crop = self._crop(box, grey=True)
        if crop is None:
            return False
        # the white glyph itself stays light: at least a quarter of the box must be darker
        quarter, seen = crop.width * crop.height / 4, 0
        for level, pixels in enumerate(crop.histogram()):
            seen += pixels
            if seen >= quarter:
                return level < _DARK_LEVEL
        return False

    def left_no_trace(self, box: Box) -> bool:
        """True when the words are not there: painted over, or in the colour of what is behind them.  The colour that the
        file gives the text is not asked: thin strokes come out far paler than it, and a pattern paints something else."""
        # the edges of the box are left out: the rim of a covering shape or of the next line is not this word
        crop = self._crop(box, inset=0.2)
        return crop is not None and all(high - low <= _FLAT for low, high in crop.getextrema())


def _hidden_reason(style: _Style, box: Box, page: Page, backdrop: _Backdrop) -> Optional[str]:
    if style.size < 3.0:
        return "tiny_font"
    if box[2] < -2 or box[0] > page.width + 2 or box[3] < -2 or box[1] > page.height + 2:
        return "off_page"
    if style.mode == raw.FPDF_TEXTRENDERMODE_INVISIBLE:
        return "invisible_text"
    if style.alpha < 40:                       # of 255: a person does not see it either
        return "transparent_text"
    if style.mode in _FILLING_MODES + _STROKING_MODES and _near_white(style.color) and not backdrop.is_dark(box):
        return "white_text"
    return None


def _read_text(textpage: Any, view: _View, page: Page, backdrop: _Backdrop, deadline: Deadline) -> None:
    tp = textpage.raw
    count = textpage.count_chars()
    if count > _MAX_CHARS_PER_PAGE:
        count, page.truncated = _MAX_CHARS_PER_PAGE, True

    styles: Dict[int, _Style] = {}
    run: Optional[_Run] = None
    invisible: List[_Run] = []                   # render-mode-3 text, judged after the page is read
    hidden_reason: Optional[str] = None
    hidden_parts: List[str] = []
    spaced = False
    visible_chars = 0
    high_surrogate = 0
    x, y = ctypes.c_double(), ctypes.c_double()
    loose = raw.FS_RECTF()

    def flush_run() -> None:
        nonlocal run
        if run is not None:
            seg = run.segment()
            if seg is not None:
                page.segments.append(seg)
        run = None

    def flush_hidden() -> None:
        nonlocal hidden_reason
        text = "".join(hidden_parts).strip()
        if hidden_reason and text:
            page.hidden.append({"text": text, "reason": hidden_reason})
        hidden_parts.clear()
        hidden_reason = None

    word: List[Tuple[str, _Style, float, float, Box, bool, float]] = []       # glyphs waiting until their word is whole
    covered: List[_Run] = []                      # words that the rendered page does not show
    # nothing can be painted over, or lie behind the text, on a page that holds nothing but text
    painted = bool(page.paths or page.images or page.shaded)

    def show(ch: str, style: _Style, start: float, end: float, box: Box, spaced: bool, baseline: float) -> None:
        nonlocal run, visible_chars
        flush_hidden()
        if run is None or not run.accepts(style, start, baseline):
            flush_run()
            run = _Run(style, baseline)
        run.add(ch, style, start, end, box, spaced)
        visible_chars += 1

    def flush_word() -> None:
        if not word:
            return
        glyphs = list(word)
        word.clear()
        style = glyphs[0][1]
        boxes = [g[4] for g in glyphs]
        box = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
        # punctuation and lone characters fill too little, or too much, of their box to be judged
        if painted and sum(g[0].isalnum() for g in glyphs) >= 2 and backdrop.left_no_trace(box):
            if not covered or not covered[-1].accepts(style, glyphs[0][2], glyphs[0][6]):
                covered.append(_Run(style, glyphs[0][6]))
            for ch, st, start, end, b, spaced, _ in glyphs:
                covered[-1].add(ch, st, start, end, b, spaced)
            return
        for glyph in glyphs:
            show(*glyph)

    for i in range(count):
        if not i % 2000:
            deadline.check("pdf-text")
        code = raw.FPDFText_GetUnicode(tp, i)
        obj = raw.FPDFText_GetTextObject(tp, i)
        if not obj or raw.FPDFText_IsGenerated(tp, i) == 1:
            spaced = True                        # PDFium's synthetic word / line breaks
            continue

        if 0xD800 <= code < 0xDC00:
            high_surrogate = code
            continue
        if 0xDC00 <= code < 0xE000:
            if not high_surrogate:
                continue
            code = 0x10000 + ((high_surrogate - 0xD800) << 10) + (code - 0xDC00)
        high_surrogate = 0
        if code in (2, 0xFFFE) and raw.FPDFText_IsHyphen(tp, i) == 1:
            code = 0x2D
        if raw.FPDFText_HasUnicodeMapError(tp, i) == 1 or code == 0 or code > 0x10FFFF:
            code = 0xFFFD
        ch = chr(code)
        if ch in "\r\n":
            spaced = True
            continue

        key = ctypes.addressof(obj.contents)
        style = styles.get(key)
        if style is None:
            style = styles[key] = _style(tp, i, obj, view)

        if not raw.FPDFText_GetCharOrigin(tp, i, x, y) or not raw.FPDFText_GetLooseCharBox(tp, i, loose):
            continue
        ox, oy = view.point(x.value, y.value)
        ux, uy = style.ux, style.uy
        nx, ny = -uy, ux                         # "down" relative to the writing direction
        corners = [view.point(px, py) for px in (loose.left, loose.right) for py in (loose.bottom, loose.top)]
        along = [px * ux + py * uy for px, py in corners]
        start, end = min(along), max(along)
        baseline = ox * nx + oy * ny
        top, low = baseline - style.ascent * style.size, baseline + style.descent * style.size
        box = _bounds([(a * ux + d * nx, a * uy + d * ny) for a in (start, end) for d in (top, low)])

        page.raw_chars += 1
        page.nonprintable += count_nonprintable(ch)

        reason = None if ch.isspace() else _hidden_reason(style, box, page, backdrop)
        if reason == "invisible_text":
            if not invisible or not invisible[-1].accepts(style, start, baseline):
                invisible.append(_Run(style, baseline))
            invisible[-1].add(ch, style, start, end, box, spaced)
            spaced = False
            continue
        if ch.isspace():
            flush_word()
            spaced = True
            continue
        if reason:
            flush_word()
            if hidden_reason != reason:
                flush_hidden()
                hidden_reason = reason
            elif spaced:
                hidden_parts.append(" ")
            hidden_parts.append(ch)
            spaced = False
            continue

        if word:
            last = word[-1]
            if (spaced or style.color != last[1].color or abs(baseline - last[6]) > 0.5 * max(style.size, 1.0)
                    or abs(start - last[3]) > 0.15 * max(style.size, 1.0)):
                flush_word()
        word.append((ch, style, start, end, box, spaced, baseline))
        spaced = False

    flush_word()
    flush_run()
    flush_hidden()

    unseen = [(r.segment(), reason) for runs, reason in ((invisible, "invisible_text"), (covered, "covered_text")) for r in runs]
    segments = [s for s, _ in unseen if s is not None]
    if not segments:
        return
    # A scan with a searchable text layer: invisible text over a page-sized picture and (almost) nothing else.
    area = page.width * page.height
    scanned = any((x1 - x0) * (y1 - y0) > 0.6 * area for x0, y0, x1, y1 in page.images)
    if scanned and visible_chars <= 0.05 * sum(s.chars for s in segments):
        page.segments.extend(segments)
        page.ocr_text_layer = True
    else:
        page.hidden.extend({"text": s.text, "reason": reason} for s, reason in unseen if s is not None)


# --------------------------------------------------------------------------- graphics

Matrix = Tuple[float, float, float, float, float, float]


def _compose(inner: Matrix, outer: Matrix) -> Matrix:
    a, b, c, d, e, f = inner
    A, B, C, D, E, F = outer
    return (a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F)


def _matrix_of(obj: Any) -> Matrix:
    m = raw.FS_MATRIX()
    if not raw.FPDFPageObj_GetMatrix(obj, m):
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    return (m.a, m.b, m.c, m.d, m.e, m.f)


def _apply(m: Matrix, x: float, y: float) -> Tuple[float, float]:
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def _read_path(obj: Any, matrix: Matrix, view: _View, page: Page) -> None:
    fill_mode, stroke = ctypes.c_int(), ctypes.c_int()
    if not raw.FPDFPath_GetDrawMode(obj, fill_mode, stroke):
        return
    if not fill_mode.value and not stroke.value:
        return
    page.paths += 1
    points = []
    x, y = ctypes.c_float(), ctypes.c_float()
    for i in range(min(raw.FPDFPath_CountSegments(obj), 2000)):
        segment = raw.FPDFPath_GetPathSegment(obj, i)
        if segment and raw.FPDFPathSegment_GetPoint(segment, x, y):
            points.append(view.point(*_apply(matrix, x.value, y.value)))
    if len(points) < 2:
        return
    x0, y0, x1, y1 = _bounds(points)
    width, height = x1 - x0, y1 - y0
    if width >= 30 and height <= 2.5:
        page.rules.append((x0, x1, (y0 + y1) / 2))


def _read_graphics(page_raw: Any, view: _View, page: Page, deadline: Deadline) -> None:
    identity: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    stack = [(raw.FPDFPage_GetObject(page_raw, i), identity, 0)
             for i in range(min(raw.FPDFPage_CountObjects(page_raw), _MAX_OBJECTS_PER_PAGE))]
    stack.reverse()
    seen = 0
    while stack and seen < _MAX_OBJECTS_PER_PAGE:
        obj, parent, depth = stack.pop()
        if not obj:
            continue
        seen += 1
        if not seen % 1000:
            deadline.check("pdf-graphics")
        kind = raw.FPDFPageObj_GetType(obj)
        page.shaded = page.shaded or kind == raw.FPDF_PAGEOBJ_SHADING
        if kind == raw.FPDF_PAGEOBJ_FORM and depth < _MAX_FORM_DEPTH:
            matrix = _compose(_matrix_of(obj), parent)
            children = min(raw.FPDFFormObj_CountObjects(obj), _MAX_OBJECTS_PER_PAGE)
            stack.extend((raw.FPDFFormObj_GetObject(obj, i), matrix, depth + 1) for i in reversed(range(children)))
        elif kind == raw.FPDF_PAGEOBJ_PATH:
            _read_path(obj, _compose(_matrix_of(obj), parent), view, page)
        elif kind == raw.FPDF_PAGEOBJ_IMAGE:
            matrix = _compose(_matrix_of(obj), parent)          # maps the unit square onto the page
            page.images.append(_bounds([view.point(*_apply(matrix, u, v)) for u in (0, 1) for v in (0, 1)]))


# --------------------------------------------------------------------------- links

def _read_links(doc: Any, page_raw: Any, textpage: Any, page: Page) -> None:
    position = ctypes.c_int(0)
    link = raw.FPDF_LINK()
    while len(page.links) < _MAX_LINKS_PER_PAGE and raw.FPDFLink_Enumerate(page_raw, position, link):
        action = raw.FPDFLink_GetAction(link)
        if not action or raw.FPDFAction_GetType(action) != raw.PDFACTION_URI:
            continue
        size = raw.FPDFAction_GetURIPath(doc.raw, action, None, 0)
        if not size:
            continue
        buf = ctypes.create_string_buffer(size)
        raw.FPDFAction_GetURIPath(doc.raw, action, buf, size)
        url = buf.value.decode("utf-8", "replace").strip()
        if not url:
            continue
        label = ""
        rect = raw.FS_RECTF()
        if raw.FPDFLink_GetAnnotRect(link, rect):
            text = textpage.get_text_bounded(
                left=min(rect.left, rect.right), bottom=min(rect.bottom, rect.top),
                right=max(rect.left, rect.right), top=max(rect.bottom, rect.top),
            )
            label = re.sub(r"\s+", " ", text).strip()[:120]
        page.links.append({"url": url, "label": label})


# --------------------------------------------------------------------------- entry point

def read_page(doc: Any, index: int, deadline: Deadline) -> Page:
    with LOCK:
        pdf_page = doc[index]
        try:
            view = _View(pdf_page)
            page = Page(width=view.width, height=view.height)
            _read_graphics(pdf_page.raw, view, page, deadline)
            textpage = pdf_page.get_textpage()
            try:
                _read_text(textpage, view, page, _Backdrop(pdf_page), deadline)
                _read_links(doc, pdf_page.raw, textpage, page)
            finally:
                textpage.close()
        finally:
            pdf_page.close()
    return page
