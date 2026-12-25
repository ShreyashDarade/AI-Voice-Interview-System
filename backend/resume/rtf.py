"""RTF reader: paragraphs with bold / size / bullets / tabs, hidden runs, hyperlinks.

Embedded objects and pictures are skipped, never decoded; ``\\objupdate`` (auto-run OLE, the
usual RTF exploit vector) rejects the file.
"""
from __future__ import annotations

import codecs
import re
from dataclasses import dataclass, replace
from typing import List, Tuple

from .blocks import Builder
from .errors import MaliciousFile
from .extract import ExtractedDoc
from .text_utils import Deadline

_TOKEN = re.compile(
    r"\\([a-zA-Z]{1,32})(-?\d{1,10})? ?|\\'([0-9a-fA-F]{2})|\\(.)|([{}])|([\r\n]+)|([^\\{}\r\n]+)", re.S)
_SKIP = {"fonttbl", "stylesheet", "info", "pict", "object", "objdata", "themedata", "datastore", "colorschememapping",
         "latentstyles", "listtable", "listoverridetable", "rsidtbl", "generator", "xmlnstbl", "filetbl", "revtbl",
         "fldinst", "shpinst", "nonshppict", "bkmkstart", "bkmkend", "atnid", "atnauthor", "annotation"}
_CHARS = {"tab": "\t", "emdash": "—", "endash": "–", "lquote": "'", "rquote": "'", "ldblquote": '"',
          "rdblquote": '"', "bullet": "•", "emspace": " ", "enspace": " ", "qmspace": " ", "cell": "\t"}
_BREAKS = {"par", "line", "row", "sect", "page", "nestrow"}
_MAX_DEPTH = 200


@dataclass
class _State:
    bold: bool = False
    size: float = 12.0
    marked: bool = False           # \\v, white and tiny text are three ways to hide; ending one does not end the others
    white: bool = False
    tiny: bool = False
    skip: bool = False
    uc: int = 1
    table: str = ""             # "colortbl" | "fldinst" | "listtext" | "header" | "footer"


def extract_rtf(data: bytes, deadline: Deadline) -> ExtractedDoc:
    if re.search(rb"\\objupdate(?![a-z])", data):
        raise MaliciousFile("RTF contains an auto-updating embedded object (\\objupdate).")
    text = data.decode("latin-1")
    b = Builder("rtf", deadline)
    cp = re.search(r"\\ansicpg(\d{3,5})", text[:4000])
    encoding = f"cp{cp.group(1)}" if cp else "cp1252"
    try:
        codecs.lookup(encoding)
    except LookupError:
        encoding = "cp1252"
    b.doc.encoding = encoding

    stack: List[_State] = []
    st = _State()
    parts: List[Tuple[str, float, bool]] = []
    bullet = False
    white: List[int] = []
    colour: List[int] = []
    colour_index = 0
    field = ""
    skip_chars = 0
    pos, n, ticks = 0, len(text), 0

    def flush() -> None:
        nonlocal parts, bullet
        joined = "".join(p[0] for p in parts)
        solid = [(len(p[0].strip()), p[1], p[2]) for p in parts if p[0].strip()]
        parts = []
        if not solid:
            b.blank()
            bullet = False
            return
        total = sum(k for k, _, _ in solid)
        b.add(joined, size=max(s for _, s, _ in solid), bullet=bullet, source=st.table or "body",
              bold=sum(k for k, _, bd in solid if bd) >= 0.6 * total)
        bullet = False

    def emit(t: str) -> None:
        nonlocal field
        if st.table == "fldinst":
            field += t
        elif st.table == "listtext" or st.skip:
            return
        elif st.marked or st.white or st.tiny:
            b.hide(t, "hidden_run")
        else:
            parts.append((t, st.size, st.bold))

    while pos < n:
        m = _TOKEN.match(text, pos)
        if not m:
            pos += 1
            continue
        pos = m.end()
        ticks += 1
        if not ticks % 5000:
            deadline.check("rtf")
        word, num, hexa, symbol, brace, _newline, plain = m.groups()
        if brace == "{":
            if len(stack) < _MAX_DEPTH:
                stack.append(replace(st))
        elif brace == "}":
            if st.table == "fldinst":
                link = re.search(r'HYPERLINK\s+"?([^"\s]+)', field)
                if link:
                    b.link(link.group(1))
            if stack:
                old = stack.pop()
                if st.table == "fldinst" and old.table != "fldinst":
                    field = ""
                st = old
        elif plain is not None:
            if st.table == "colortbl":
                for ch in plain:
                    if ch == ";":
                        if colour and min(colour) >= 240:
                            white.append(colour_index)
                        colour, colour_index = [], colour_index + 1
                continue
            if skip_chars:
                k = min(skip_chars, len(plain))
                plain, skip_chars = plain[k:], skip_chars - k
            if plain:
                emit(plain.encode("latin-1", "replace").decode(encoding, "replace"))
        elif hexa is not None:
            if skip_chars:
                skip_chars -= 1
            else:
                emit(bytes([int(hexa, 16)]).decode(encoding, "replace"))
        elif symbol is not None:
            if symbol == "*":
                nxt = re.compile(r"\s*\\([a-zA-Z]+)").match(text, pos)
                if not nxt or nxt.group(1) != "fldinst":
                    st.skip = True
            elif symbol in "\\{}":
                emit(symbol)
            elif symbol == "~":
                emit(" ")
            elif symbol == "_":
                emit("-")
            elif symbol in "\r\n":
                flush()
        elif word is not None:
            value = int(num) if num is not None else None
            if word == "bin":
                pos += max(0, value or 0)
            elif word == "u" and value is not None:
                emit(chr(value % 65536) if not 0xD800 <= value % 65536 <= 0xDFFF else "")
                skip_chars = st.uc
            elif word == "uc":
                st.uc = max(0, min(value if value is not None else 1, 16))
            elif word == "colortbl":
                st.table, st.skip = "colortbl", False
            elif word == "fldinst":
                st.table, st.skip, field = "fldinst", False, ""
            elif word in ("listtext", "pntext"):
                st.table, st.skip = "listtext", False
                bullet = True
            elif word in ("header", "headerf", "headerr", "headerl"):
                flush()
                st.table = "header"
            elif word in ("footer", "footerf", "footerr", "footerl"):
                flush()
                st.table = "footer"
            elif word in _SKIP:
                st.skip = True
                if word in ("object", "objdata"):
                    b.flag("rtf_embedded_object", "medium", "The RTF file embeds an object (not opened).")
            elif st.skip or st.table == "colortbl":
                if st.table == "colortbl" and word in ("red", "green", "blue"):
                    colour.append(value or 0)
            elif word in _BREAKS:
                flush()
            elif word in _CHARS:
                emit(_CHARS[word])
            elif word == "b":
                st.bold = value != 0
            elif word == "v":
                st.marked = value != 0
            elif word == "fs" and value:
                st.size = value / 2
                st.tiny = st.size < 3
            elif word == "cf":
                st.white = value in white
            elif word == "plain":
                st.bold, st.marked, st.white, st.tiny, st.size = False, False, False, False, 12.0
            elif word == "ls":
                bullet = True
    flush()
    return b.finish("RTF file")
