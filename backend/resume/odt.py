"""OpenDocument text: a defensive XML walk (no DTD / entities), same limits as DOCX."""
from __future__ import annotations

import io
import re
import zipfile
from typing import Any, Dict, List, Tuple

from .blocks import Builder
from .errors import ResumeParseError
from .extract import ExtractedDoc, _near_white_hex, _parse_xml
from .text_utils import Deadline
from .validate import Limits, safe_read_member

_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
_FO = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
_XLINK = "http://www.w3.org/1999/xlink"
_MAX_DEPTH = 60

Seg = Tuple[str, Dict[str, Any]]


def _q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


def _load_styles(root, styles: Dict[str, Dict[str, Any]]) -> None:
    for st in root.iter(_q(_STYLE, "style")):
        name = st.get(_q(_STYLE, "name"))
        if not name:
            continue
        props: Dict[str, Any] = {"parent": st.get(_q(_STYLE, "parent-style-name"))}
        tp = st.find(_q(_STYLE, "text-properties"))
        if tp is not None:
            size = re.match(r"([\d.]+)pt$", tp.get(_q(_FO, "font-size")) or "")
            if size:
                props["size"] = float(size.group(1))
            if tp.get(_q(_FO, "font-weight")):
                props["bold"] = tp.get(_q(_FO, "font-weight")) != "normal"
            if tp.get(_q(_FO, "color")):
                props["white"] = _near_white_hex(tp.get(_q(_FO, "color")).lstrip("#").lower())
            if tp.get(_q(_TEXT, "display")) == "none":
                props["none"] = True
        styles[name] = props


def _not_shown(el) -> bool:
    """Sections, rows and cells can be switched off as a whole."""
    return el.get(_q(_TEXT, "display")) in ("none", "condition") or el.get(_q(_TABLE, "visibility")) in ("collapse", "filter") \
        or el.get(_q(_TABLE, "display")) == "false"


def _hidden_paragraph(el) -> bool:
    """A text:hidden-paragraph field switches off the whole paragraph that holds it, wherever it stands in it.  It counts as active
    unless the file says it is not; a condition that is plainly true wins over that."""
    for mark in el.iter(_q(_TEXT, "hidden-paragraph")):
        if next(mark.iterancestors(_q(_TEXT, "p"), _q(_TEXT, "h")), None) != el:
            continue                                                     # belongs to a paragraph inside a frame in this one
        condition = (mark.get(_q(_TEXT, "condition")) or "").rpartition(":")[2].strip().lower()
        if mark.get(_q(_TEXT, "is-hidden")) != "false" or condition in ("true", "1", "1==1"):
            return True
    return False


def _used_masters(sroot, croot, body) -> set:
    """Names of the master pages that the text reaches: the others' headers are on no page."""
    masters = {m.get(_q(_STYLE, "name")): m.get(_q(_STYLE, "next-style-name"))
               for m in sroot.iter(_q(_STYLE, "master-page"))}
    named = {st.get(_q(_STYLE, "name")): st.get(_q(_STYLE, "master-page-name"))
             for root in (sroot, croot) for st in root.iter(_q(_STYLE, "style")) if st.get(_q(_STYLE, "master-page-name"))}

    def master_of(el):
        return named.get(el.get(_q(_TEXT, "style-name")) or el.get(_q(_TABLE, "style-name")))

    used = {master_of(el) for el in body.iter()} - {None}
    first = next(body.iter(_q(_TEXT, "p"), _q(_TEXT, "h"), _q(_TABLE, "table")), None)
    if first is None or master_of(first) not in masters:               # the first page is then the standard one
        used.add("Standard" if "Standard" in masters else next(iter(masters), None))
    todo = list(used)
    while todo:
        following = masters.get(todo.pop())
        if following and following not in used:
            used.add(following)
            todo.append(following)
    return used


class _Walker:
    def __init__(self, styles: Dict[str, Dict[str, Any]], b: Builder):
        self.styles = styles
        self.b = b

    def style(self, name, base: Dict[str, Any]) -> Dict[str, Any]:
        chain = []
        while name in self.styles and len(chain) < 10:
            chain.append(self.styles[name])
            name = self.styles[name]["parent"]
        out = dict(base)
        for props in reversed(chain):
            out.update({k: v for k, v in props.items() if k != "parent"})
        return out

    def inline(self, el, st: Dict[str, Any], segs: List[Seg], frames: list, depth: int) -> None:
        def put(t: str, s: Dict[str, Any]) -> None:
            if not t:
                return
            size = s.get("size", 11.0)
            if s.get("none") or s.get("white") or size < 3:
                self.b.hide(t, "hidden_run")
            else:
                segs.append((t, s))

        if depth > _MAX_DEPTH:
            return
        put(el.text or "", st)
        for child in el:
            tag = child.tag
            if tag == _q(_TEXT, "tab"):
                put("\t", st)
            elif tag == _q(_TEXT, "s"):
                put(" " * min(int(child.get(_q(_TEXT, "c")) or 1) if (child.get(_q(_TEXT, "c")) or "1").isdigit() else 1, 40), st)
            elif tag == _q(_TEXT, "line-break"):
                put("\n", st)
            elif tag == _q(_TEXT, "span"):
                self.inline(child, self.style(child.get(_q(_TEXT, "style-name")), st), segs, frames, depth + 1)
            elif tag == _q(_TEXT, "a"):
                label = "".join(child.itertext())
                self.b.link(child.get(_q(_XLINK, "href")) or "", label)
                self.inline(child, st, segs, frames, depth + 1)
            elif isinstance(tag, str) and tag.endswith("}frame"):
                frames.append(child)
            elif isinstance(tag, str) and (tag.endswith(("}hidden-text", "}hidden-paragraph")) or _not_shown(child)):
                self.b.hide("".join(child.itertext()), "hidden_run")
            elif isinstance(tag, str) and not tag.endswith(("}note", "}annotation", "}tracked-changes")):
                self.inline(child, st, segs, frames, depth + 1)
            put(child.tail or "", st)

    def paragraph(self, el, bullet: bool, source: str, depth: int) -> None:
        if _hidden_paragraph(el):
            self.b.hide("".join(el.itertext()), "hidden_run")
            return
        st = self.style(el.get(_q(_TEXT, "style-name")), {})
        segs: List[Seg] = []
        frames: list = []
        self.inline(el, st, segs, frames, depth)
        text = "".join(t for t, _ in segs)
        if text.strip():
            solid = [(len(t.strip()), s) for t, s in segs if t.strip()]
            total = sum(n for n, _ in solid)
            heading = el.tag == _q(_TEXT, "h")
            self.b.add(text, size=max(s.get("size", 14.0 if heading else 11.0) for _, s in solid), bullet=bullet,
                       bold=sum(n for n, s in solid if s.get("bold")) >= 0.6 * total, heading=heading, source=source)
        else:
            self.b.blank()
        for frame in frames:
            self.blocks(frame, False, "textbox", depth + 1)

    def blocks(self, el, bullet: bool, source: str, depth: int = 0) -> None:
        if depth > _MAX_DEPTH:
            return
        for child in el:
            tag = child.tag
            if isinstance(tag, str) and _not_shown(child):
                self.b.hide("".join(child.itertext()), "hidden_run")
                continue
            if tag in (_q(_TEXT, "p"), _q(_TEXT, "h")):
                self.paragraph(child, bullet, source, depth + 1)
                bullet = False
            elif tag == _q(_TEXT, "list-item"):
                self.blocks(child, True, source, depth + 1)
            elif tag == _q(_TABLE, "table-row"):
                self.row(child, source, depth + 1)
            elif isinstance(tag, str) and not tag.endswith(("}tracked-changes", "}annotation", "}image", "}object")):
                self.blocks(child, bullet, source, depth + 1)

    def row(self, row, source: str, depth: int) -> None:
        cells = []
        for cell in row.findall(_q(_TABLE, "table-cell")):
            start = len(self.b.doc.lines)
            self.blocks(cell, False, "table", depth + 1)
            cells.append(self.b.doc.lines[start:])
            del self.b.doc.lines[start:]
        filled = [c for c in cells if c]
        if 2 <= len(filled) <= 4 and all(len(c) == 1 and not c[0].is_bullet for c in filled):
            first = filled[0][0]
            first.text = "\t".join(c[0].text for c in filled)
            self.b.doc.lines.append(first)
        else:
            for c in filled:
                self.b.doc.lines.extend(c)


def extract_odt(data: bytes, limits: Limits, deadline: Deadline) -> ExtractedDoc:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, NotImplementedError, OSError, EOFError) as exc:
        raise ResumeParseError(f"corrupt ODT: {exc}") from exc
    with zf:
        b = Builder("odt-xml", deadline)
        styles: Dict[str, Dict[str, Any]] = {}
        headers = []
        try:
            sroot = _parse_xml(safe_read_member(zf, "styles.xml", limits))
        except KeyError:
            sroot = None
        try:
            croot = _parse_xml(safe_read_member(zf, "content.xml", limits))
        except KeyError as exc:
            raise ResumeParseError("ODT has no content.xml") from exc
        if sroot is not None:
            _load_styles(sroot, styles)
        _load_styles(croot, styles)
        deadline.check("odt-styles")
        walker = _Walker(styles, b)
        body = croot.find(f"{_q(_OFFICE, 'body')}/{_q(_OFFICE, 'text')}")
        if body is None:
            raise ResumeParseError("ODT is not a text document")
        if sroot is not None:
            used = _used_masters(sroot, croot, body)
            headers = [h for m in sroot.iter(_q(_STYLE, "master-page")) if m.get(_q(_STYLE, "name")) in used
                       for h in m.findall(_q(_STYLE, "header")) if h.get(_q(_STYLE, "display")) != "false"][:4]
        for header in headers:
            walker.blocks(header, False, "header")
        walker.blocks(body, False, "body")
        if any(n.startswith(("Basic/", "Scripts/")) for n in zf.namelist()):
            b.flag("embedded_macros", "medium", "The document carries macros (not run).")
        return b.finish("ODT")
