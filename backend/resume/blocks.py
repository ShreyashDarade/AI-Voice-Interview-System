"""Line builder shared by the markup formats (LaTeX, RTF, ODT, HTML, Markdown).

They have no page geometry, so reading order is document order and styling (size, bold,
heading, bullet) is what the source declares.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

from .errors import EmptyResume
from .extract import ExtractedDoc, Line, is_numbered_marker, strip_bullet
from .text_utils import Deadline, count_nonprintable, normalize_line

MAX_LINES = 5_000
BODY_SIZE = 11.0


class Builder:
    def __init__(self, method: str, deadline: Deadline):
        self.doc = ExtractedDoc(method=method, pages=1)
        self.deadline = deadline
        self._blank = False
        self._n = 0

    def add(self, text: str, size: float = BODY_SIZE, bold: bool = False, bullet: bool = False,
            heading: bool = False, source: str = "body") -> None:
        doc = self.doc
        for raw in text.split("\n"):
            doc.raw_chars += len(raw)
            doc.nonprintable += count_nonprintable(raw)
            norm = normalize_line(raw)
            norm = re.sub(r" *\t[ \t]*", "\t", norm)
            if not norm:
                self._blank = True
                continue
            body, marked = strip_bullet(norm)
            body = body.strip()
            if not body or len(doc.lines) >= MAX_LINES:
                continue
            doc.lines.append(Line(
                text=body, font_size=float(size), is_bold=bold, is_bullet=bullet or marked, heading_style=heading,
                numbered=(not bullet) and marked and is_numbered_marker(norm), blank_before=self._blank,
                source=source,
            ))
            self._blank = False
            self._n += 1
            if not self._n % 500:
                self.deadline.check("markup")

    def blank(self) -> None:
        self._blank = True

    def link(self, url: str, label: str = "") -> None:
        url = (url or "").strip()
        if re.match(r"(?i)(?:https?://|mailto:|tel:|www\.)", url) and len(self.doc.links) < 200:
            self.doc.links.append({"url": url[:500], "label": label.strip()[:120], "page": 1})

    def hide(self, text: str, reason: str) -> None:
        text = text.strip()
        if text and len(self.doc.hidden) < 500:
            self.doc.hidden.append({"text": text[:500], "reason": reason, "page": 1})

    def flag(self, code: str, severity: str, message: str, details: Dict[str, Any] | None = None) -> None:
        if all(f["code"] != code for f in self.doc.flags):
            self.doc.flags.append({"code": code, "severity": severity, "message": message, "details": details or {}})

    def finish(self, what: str) -> ExtractedDoc:
        lines: List[Line] = self.doc.lines
        n = max(len(lines), 1)
        for i, ln in enumerate(lines):
            ln.ry0, ln.ry1 = i / n, (i + 1) / n
            ln.bbox = (0.0, float(i), 0.0, float(i))
        if not lines:
            raise EmptyResume(f"{what} contains no visible text")
        return self.doc
