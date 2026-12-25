r"""LaTeX resume source, read **as data**.

Nothing is compiled, no file is opened and no path is followed: ``\input``, ``\include``,
``\write``, ``\openout``... have their argument dropped. A small scanner expands the common resume
macros (moderncv, "Jake's resume", AltaCV, awesome-cv, res.cls, plain article) and accents; an
unknown macro simply lets the text of its arguments through. Zero-argument ``\newcommand`` text
shortcuts are expanded with a fixed budget, so definitions cannot loop or blow up.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Dict, List, Optional, Tuple

from .blocks import BODY_SIZE, Builder
from .errors import ResumeParseError
from .extract import ExtractedDoc
from .text_utils import Deadline, count_nonprintable

_MAX_DEPTH = 40
_MAX_WORK = 4_000_000       # characters scanned, including re-scanned arguments and macro expansions
_MAX_EXPANSIONS = 400
_MAX_OPTIONAL = 300

_ACCENTS = {"'": "\u0301", "`": "\u0300", "^": "\u0302", '"': "\u0308", "~": "\u0303", "=": "\u0304", ".": "\u0307",
            "c": "\u0327", "v": "\u030c", "u": "\u0306", "H": "\u030b", "k": "\u0328", "r": "\u030a", "d": "\u0323",
            "b": "\u0331"}
_SYMBOLS = {
    "o": "ø", "O": "Ø", "aa": "å", "AA": "Å", "ss": "ß", "ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ", "l": "ł", "L": "Ł",
    "i": "i", "j": "j", "dj": "đ", "DJ": "Đ", "LaTeX": "LaTeX", "TeX": "TeX", "textbar": "|", "textbackslash": " ",
    "textbullet": "•", "bullet": "•", "cdot": "·", "cdotp": "·", "diamond": "|", "textperiodcentered": "·",
    "textendash": "–", "textemdash": "—", "ldots": "...", "dots": "...", "textasciitilde": "~", "sim": "~",
    "mid": "|", "vert": "|", "pipe": "|", "times": "x", "textregistered": "", "texttrademark": "", "copyright": "",
    "rightarrow": "->", "to": "->", "textrightarrow": "->", "textasciicircum": "^", "slash": "/",
}
_SIZES = {"tiny": 6, "scriptsize": 8, "footnotesize": 9, "small": 10, "normalsize": 11, "large": 12, "Large": 14,
          "LARGE": 17, "huge": 20, "Huge": 25}
_BOLD_SWITCH = {"bfseries", "bf", "scshape", "sc", "bold"}
_BOLD_ARG = {"textbf", "textsc", "mathbf"}

# commands whose arguments are layout / file names: name -> number of brace groups dropped
_DROP = {
    "documentclass": 1, "usepackage": 1, "RequirePackage": 1, "input": 1, "include": 1, "includeonly": 1,
    "InputIfFileExists": 3, "openin": 0, "openout": 0, "write": 1, "immediate": 0, "read": 0, "catcode": 0,
    "special": 1, "includegraphics": 1, "bibliography": 1, "bibliographystyle": 1, "addbibresource": 1,
    "printbibliography": 0, "nocite": 1, "cite": 1, "vspace": 1, "hspace": 1, "setlength": 2, "addtolength": 2,
    "setcounter": 2, "addtocounter": 2, "setbool": 2, "definecolor": 3, "colorlet": 2, "color": 1, "pagecolor": 1,
    "geometry": 1, "pagestyle": 1, "thispagestyle": 1, "label": 1, "ref": 1, "pageref": 1, "rule": 2, "fontsize": 2,
    "setmainfont": 1, "setsansfont": 1, "setmonofont": 1, "newfontfamily": 2, "usefont": 4, "fontfamily": 1,
    "hypersetup": 1, "urlstyle": 1, "titleformat": 5, "titlespacing": 4, "titlerule": 0, "photo": 1, "photoR": 2,
    "photoL": 2, "moderncvstyle": 1, "moderncvcolor": 1, "moderncvtheme": 1, "faIcon": 1, "columnratio": 1,
    "fancyhead": 1, "fancyfoot": 1, "makecvfooter": 3, "born": 1, "quote": 1, "extrainfo": 1, "raisebox": 1,
    "newtheorem": 2, "NewInfoField": 2, "wheelchart": 3, "phantom": 1, "vphantom": 1, "hphantom": 1,
    "defaultfontfeatures": 1, "pdfgentounicode": 0, "begingroup": 0, "endgroup": 0,
}
_BREAKS = {"\\", "newline", "par", "linebreak", "newpage", "clearpage", "medskip", "smallskip", "bigskip",
           "divider", "switchcolumn", "makecvtitle", "makecvheader", "maketitle", "columnbreak", "cr", "tabularnewline"}
_TABS = {"hfill", "hfil", "quad", "qquad", "dotfill", "hrulefill"}
_HEADINGS = {"section", "cvsection", "sectiontitle", "cvmainsection", "resheading"}
_SUBHEADINGS = {"subsection", "subsubsection", "cvsubsection"}
_BOXED = {"tabular": 1, "tabular*": 2, "tabularx": 2, "minipage": 1, "multicols": 1, "paracol": 1, "array": 1,
          "longtable": 1, "tabulary": 2, "adjustwidth": 2}
_SOCIAL = {"linkedin": "linkedin.com/in/", "github": "github.com/", "gitlab": "gitlab.com/",
           "twitter": "twitter.com/", "stackoverflow": "stackoverflow.com/users/", "medium": "medium.com/",
           "kaggle": "kaggle.com/", "leetcode": "leetcode.com/"}


def _strip_comments(src: str) -> str:
    return re.sub(r"(?m)((?:^|[^\\])(?:\\\\)*)%.*$", r"\1", src)


class _Scanner:
    """Cursor over one string: brace groups and optional arguments."""

    def __init__(self, s: str):
        self.s = s
        self.i = 0
        # matching braces, found in one pass: unbalanced input must not cost a rescan per "{"
        self.close: Dict[int, int] = {}
        opened: List[int] = []
        for m in re.finditer(r"\\.|[{}]", s, re.S):
            if m.group(0) == "{":
                opened.append(m.start())
            elif m.group(0) == "}" and opened:
                self.close[opened.pop()] = m.start()

    def skip_space(self) -> None:
        while self.i < len(self.s) and self.s[self.i] in " \t\r\n":
            self.i += 1

    def _enclosed(self, opener: str) -> Optional[str]:
        mark = self.i
        self.skip_space()
        start = self.i
        if start < len(self.s) and self.s[start] == opener:
            if opener == "{":
                end = self.close.get(start, -1)
            else:                                   # optional argument: "]" outside braces, nearby
                end, j, limit = -1, start + 1, min(len(self.s), start + _MAX_OPTIONAL)
                while j < limit:
                    c = self.s[j]
                    if c == "\\":
                        j += 1
                    elif c == "{":
                        j = self.close.get(j, limit)
                    elif c == "]":
                        end = j
                        break
                    j += 1
            if end >= 0:
                self.i = end + 1
                return self.s[start + 1:end]
        self.i = mark
        return None

    def group(self) -> Optional[str]:
        return self._enclosed("{")

    def optional(self) -> Optional[str]:
        return self._enclosed("[")

    def groups(self, maximum: int) -> List[str]:
        out: List[str] = []
        while len(out) < maximum:
            self.optional()
            g = self.group()
            if g is None:
                break
            out.append(g)
        return out


class _Latex:
    def __init__(self, builder: Optional[Builder], shared: "_Latex | None" = None):
        self.b = builder
        self.parts: List[Tuple[str, float, bool]] = []
        self.size = BODY_SIZE
        self.bold = False
        self.bullet = False
        self.hidden = False
        if shared is None:
            self.cls = ""
            self.head: Dict[str, List[str]] = {}
            self.macros: Dict[str, str] = {}
            self.work = 0
            self.expansions = 0
            self.links: List[Tuple[str, str]] = []
            self.root = self
        else:
            self.root = shared.root

    # ---- output ----
    def text(self, t: str) -> None:
        if not t:
            return
        if self.hidden and self.b is not None:
            self.b.hide(t, "white_text")
            return
        self.parts.append((t, self.size, self.bold))

    def flush(self, heading: bool = False) -> None:
        if self.b is None:          # inline rendering keeps the separators
            if self.parts and not self.parts[-1][0].endswith("\n"):
                self.parts.append(("\n", self.size, self.bold))
            return
        text = "".join(p[0] for p in self.parts)
        text = re.sub(r"(?:\s*[,|·•])+\s*$", "", re.sub(r"^\s*[,|·]\s*", "", text))
        solid = [(len(p[0].strip()), p[1], p[2]) for p in self.parts if p[0].strip()]
        self.parts = []
        if not solid or not text.strip():
            return
        size = max(s for _, s, _ in solid)
        total = sum(n for n, _, _ in solid)
        bold = sum(n for n, _, bd in solid if bd) >= 0.6 * total
        self.b.add(text, size=size, bold=bold or heading, bullet=self.bullet, heading=heading)
        self.bullet = False

    def line(self, text: str, bold: bool = False, size: float = BODY_SIZE, bullet: bool = False,
             heading: bool = False) -> None:
        self.flush()
        text = text.strip(" \t,|")
        if not text:
            return
        if self.b is None:
            self.text(text)
            self.flush()
            return
        self.b.add(text, size=size, bold=bold, bullet=bullet, heading=heading)

    def inline(self, raw: str, depth: int) -> str:
        sub = _Latex(None, self)
        sub.render(raw, depth + 1)
        out = "".join(p[0] for p in sub.parts)
        return re.sub(r"\s*\n\s*", " ", out).strip(" \n")

    # ---- scanning ----
    def render(self, src: str, depth: int = 0) -> None:
        root = self.root
        if depth > _MAX_DEPTH:
            return
        root.work += len(src)
        if root.work > _MAX_WORK:
            raise ResumeParseError("LaTeX source expands to too much text")
        sc = _Scanner(src)
        n = len(src)
        stack: List[Tuple[float, bool, bool]] = []
        ticks = 0
        while sc.i < n:
            ticks += 1
            if not ticks % 2000 and self.b is not None:
                self.b.deadline.check("latex")
            c = src[sc.i]
            if c == "\\":
                sc.i += 1
                m = re.compile(r"[A-Za-z@]+\*?").match(src, sc.i)
                if m:
                    name = m.group(0).rstrip("*")
                    sc.i = m.end()
                    self.command(name, sc, depth)
                else:
                    self.control(src[sc.i:sc.i + 1], sc, depth)
                continue
            sc.i += 1
            if c == "{":
                stack.append((self.size, self.bold, self.hidden))
            elif c == "}":
                if stack:
                    self.size, self.bold, self.hidden = stack.pop()
            elif c == "&":
                self.text("\t")
            elif c == "~":
                self.text(" ")
            elif c == "$":
                continue
            elif c == "\n":
                if re.compile(r"[ \t]*\n").match(src, sc.i):
                    self.flush()
                else:
                    self.text(" ")
            elif c == "-" and src.startswith("--", sc.i):
                self.text("—")
                sc.i += 2
            elif c == "-" and src.startswith("-", sc.i):
                self.text("–")
                sc.i += 1
            elif c == "`" and src.startswith("`", sc.i) or c == "'" and src.startswith("'", sc.i):
                self.text('"')
                sc.i += 1
            else:
                m = re.compile(r"[^\\{}&~$\n\-`']+").match(src, sc.i - 1)
                if m:
                    self.text(m.group(0))
                    sc.i = m.end()
                else:
                    self.text(c)

    def control(self, ch: str, sc: _Scanner, depth: int) -> None:
        """A one-character control sequence."""
        sc.i += 1
        if ch == "\\":
            sc.optional()
            self.flush()
        elif ch in _ACCENTS:
            self.accent(ch, sc, depth)
        elif ch in "&%$#_{}":
            self.text(ch)
        elif ch in " ,;:\n/":
            self.text("" if ch == "/" else " ")
        elif ch in "[]()":
            pass

    def accent(self, mark: str, sc: _Scanner, depth: int) -> None:
        arg = sc.group()
        if arg is None:
            sc.skip_space()
            m = re.compile(r"\\[ij](?![A-Za-z])|[A-Za-z]").match(sc.s, sc.i)
            if not m:
                return
            arg, sc.i = m.group(0), m.end()
        base = self.inline(arg, depth)
        if base:
            self.text(unicodedata.normalize("NFC", base[0] + _ACCENTS[mark] + base[1:]))

    def command(self, name: str, sc: _Scanner, depth: int) -> None:
        root = self.root
        if name in _ACCENTS:
            self.accent(name, sc, depth)
        elif name in _SYMBOLS:
            self.text(_SYMBOLS[name])
            if sc.s.startswith("{}", sc.i):
                sc.i += 2
        elif name in _BREAKS:
            sc.optional()
            self.flush()
        elif name in _TABS:
            self.text("\t")
        elif name in _SIZES:
            self.size = _SIZES[name]
        elif name in _BOLD_SWITCH:
            self.bold = True
        elif name in _BOLD_ARG:
            arg = sc.group()
            if arg is not None:
                was, self.bold = self.bold, True
                self.render(arg, depth + 1)
                self.bold = was
        elif name in _HEADINGS or name in _SUBHEADINGS:
            sc.optional()
            arg = sc.group()
            if arg is not None:
                title = self.inline(re.sub(r"\\(?:centerline|MakeUppercase|uppercase)\b", "", arg), depth)
                if name in _HEADINGS:
                    self.line(title, bold=True, size=14, heading=True)
                else:
                    self.line(title, bold=True, size=12)
        elif name == "begin":
            self.begin(sc, depth)
        elif name == "end":
            sc.group()
            self.flush()
        elif name == "item":
            self.flush()
            self.bullet = True
            label = sc.optional()
            if label:
                self.render(label, depth + 1)
                self.text(" ")
        elif name in ("newcommand", "renewcommand", "providecommand", "newenvironment", "renewenvironment", "def",
                      "gdef", "edef", "xdef", "let"):
            self.definition(name, sc)
        elif name in ("iffalse",):
            end = sc.s.find("\\fi", sc.i)
            stop = len(sc.s) if end < 0 else end
            if self.b is not None:
                self.b.hide(sc.s[sc.i:stop], "disabled_block")
            sc.i = stop + 3
        elif name in _DROP:
            sc.optional()
            if name in ("write", "openout", "openin", "read"):
                m = re.compile(r"\s*-?\d*\s*=?\s*").match(sc.s, sc.i)
                sc.i = m.end() if m else sc.i
            for _ in range(_DROP[name]):
                sc.optional()
                if sc.group() is None:
                    break
            sc.optional()
        elif name in ("textcolor", "colorbox"):
            sc.optional()
            colour = (sc.group() or "").strip().lower()
            arg = sc.group()
            if arg is not None:
                was, self.hidden = self.hidden, self.hidden or (name == "textcolor" and colour == "white")
                self.render(arg, depth + 1)
                self.hidden = was
        elif name in ("href", "hyperref"):
            sc.optional()
            url = (sc.group() or "").replace("\\", "")
            label = sc.group()
            shown = self.inline(label, depth) if label is not None else url
            root.links.append((url, shown))
            self.text(shown)
            if url.lower().startswith("mailto:") and "@" not in shown:
                self.text(" " + url[7:])
        elif name == "url":
            url = (sc.group() or "").replace("\\", "")
            root.links.append((url if "//" in url else "https://" + url, url))
            self.text(url)
        elif name in root.macros and root.expansions < _MAX_EXPANSIONS:
            root.expansions += 1
            if sc.s.startswith("{}", sc.i):
                sc.i += 2
            self.render(root.macros[name], depth + 1)
        elif not self.resume_macro(name, sc, depth):
            if name.startswith("fa"):           # fontawesome icon: no text
                sc.optional()
            else:
                m = re.compile(r"[ \t]+").match(sc.s, sc.i)
                if m:
                    sc.i = m.end()

    def definition(self, name: str, sc: _Scanner) -> None:
        sc.skip_space()
        if name in ("def", "gdef", "edef", "xdef", "let"):
            m = re.compile(r"\\[A-Za-z@]+[^{\n]{0,80}").match(sc.s, sc.i)
            if m:
                sc.i = m.end()
            if name != "let":
                sc.group()
            return
        target = sc.group()
        if target is None:
            m = re.compile(r"\\[A-Za-z@]+").match(sc.s, sc.i)
            if not m:
                return
            target, sc.i = m.group(0), m.end()
        nargs = sc.optional()
        sc.optional()
        body = sc.group()
        if name.endswith("environment"):
            sc.group()
            return
        key = target.strip().lstrip("\\")
        if (body is not None and not nargs and name == "newcommand" and len(body) <= 200 and "#" not in body
                and re.fullmatch(r"[A-Za-z]+", key) and "\\" + key not in body and len(self.root.macros) < 200):
            self.root.macros[key] = body

    def begin(self, sc: _Scanner, depth: int) -> None:
        env = (sc.group() or "").strip()
        self.flush()
        if env in ("comment", "filecontents", "filecontents*", "tikzpicture"):
            end = sc.s.find("\\end{%s}" % env, sc.i)
            stop = len(sc.s) if end < 0 else end
            if env == "comment" and self.b is not None:
                self.b.hide(sc.s[sc.i:stop], "disabled_block")
            sc.i = stop
        elif env == "rSection":
            title = sc.group()
            if title is not None:
                self.line(self.inline(title, depth), bold=True, size=14, heading=True)
        elif env in _BOXED:
            sc.optional()
            for _ in range(_BOXED[env]):
                if sc.group() is None:
                    break
                sc.optional()
        else:
            sc.optional()

    def resume_macro(self, name: str, sc: _Scanner, depth: int) -> bool:
        """The macros of the common resume classes. Returns False when ``name`` is not one of them."""
        root = self.root

        def args(k: int) -> List[str]:
            got = sc.groups(k)
            return got + [""] * (k - len(got))

        def flat(values: List[str]) -> List[str]:
            return [self.inline(v, depth) for v in values]

        def pair(left: str, right: str) -> str:
            return f"{left}\t{right}" if left and right else left or right

        if name in ("name", "firstname", "familyname", "lastname"):
            got = flat(sc.groups(2))
            value = " ".join(g for g in got if g)
            if value:
                if name == "name":
                    root.head["name"] = [value]
                elif name == "firstname":
                    root.head.setdefault("name", []).insert(0, value)
                else:
                    root.head.setdefault("name", []).append(value)
        elif name in ("email", "emailaddress"):
            sc.optional()
            v = self.inline(sc.group() or "", depth)
            root.head.setdefault("contact", []).append(v)
        elif name in ("phone", "mobile", "cellphone"):
            sc.optional()
            v = self.inline(sc.group() or "", depth)
            if not re.search(r"(?i)fax", sc.s[max(0, sc.i - len(v) - 12):sc.i]):
                root.head.setdefault("contact", []).append(v)
        elif name in ("homepage", "location", "mailaddress", "address"):
            got = [g for g in flat(sc.groups(3)) if g]
            if got:
                root.head.setdefault("contact", []).append(", ".join(got))
        elif name == "social":
            kind = (sc.optional() or "").strip().lower()
            v = self.inline(sc.group() or "", depth)
            if kind in _SOCIAL and v:
                root.head.setdefault("contact", []).append(_SOCIAL[kind] + v)
        elif name in _SOCIAL:
            sc.optional()
            v = self.inline(sc.group() or "", depth)
            if v:
                root.head.setdefault("contact", []).append(v if "/" in v else _SOCIAL[name] + v)
        elif name in ("tagline", "position") or (name == "title" and "res" != root.cls):
            v = self.inline(sc.group() or "", depth)
            if v:
                root.head["title"] = [v]
        elif name == "cventry":
            got = sc.groups(6)
            if len(got) >= 6 or "moderncv" in root.cls:
                got += [""] * (6 - len(got))
                dates, title, org, city, grade = flat(got[:5])
                desc = got[5]
            else:
                got += [""] * (5 - len(got))
                title, org, city, dates = flat(got[:4])
                grade, desc = "", got[4]
            self.line(pair(title, dates), bold=True)
            self.line(pair(org, ", ".join(x for x in (city, grade) if x)))
            self.render(desc, depth + 1)
            self.flush()
        elif name == "cvevent":
            title, org, dates, where = flat(args(4))
            self.line(pair(title, dates), bold=True)
            self.line(pair(org, where))
        elif name in ("resumeSubheading", "resumeQuadHeading"):
            a, b, c, d = flat(args(4))
            self.line(pair(a, b), bold=True)
            self.line(pair(c, d))
        elif name in ("resumeSubSubheading", "resumeProjectHeading", "resumeTrioHeading"):
            got = flat(sc.groups(3))
            self.line("\t".join(g for g in got if g), bold=True)
        elif name in ("resumeItem", "resumeSubItem", "resumeSubItemNH"):
            got = flat(sc.groups(2))
            self.line(": ".join(g for g in got if g), bullet=True)
        elif name == "cvitem":
            label, value = flat(args(2))
            self.line(f"{label}: {value}" if label and value else value or label)
        elif name == "cvdoubleitem":
            a, b, c, d = flat(args(4))
            self.line(f"{a}: {b}" if b else "")
            self.line(f"{c}: {d}" if d else "")
        elif name in ("cvlistitem", "cvlistdoubleitem"):
            for v in flat(sc.groups(2)):
                self.line(v, bullet=True)
        elif name == "cvitemwithcomment":
            a, b, c = flat(args(3))
            self.line(" - ".join(x for x in (a, b, c) if x))
        elif name == "cvskill":
            a, b = flat(args(2))
            self.line(a if re.fullmatch(r"[\d.]*", b) else f"{a}: {b}")
        elif name == "cvtag":
            self.text(self.inline(sc.group() or "", depth) + ", ")
        elif name == "cvachievement":
            _, title, desc = flat(args(3))
            self.line(title, bold=True)
            self.line(desc)
        elif name == "cvhonor":
            a, b, c, d = flat(args(4))
            self.line(pair(", ".join(x for x in (a, b, c) if x), d))
        elif name == "cvref":
            sc.groups(4)
        elif name in ("employer", "dates", "title", "keywords"):
            v = sc.group()
            if v is None:
                return True
            self.line(self.inline(v, depth))
        else:
            return False
        return True


def extract_tex(data: bytes, deadline: Deadline) -> ExtractedDoc:
    from .validate import decode_text

    text, enc = decode_text(data)
    src = _strip_comments(text.replace("\r\n", "\n").replace("\r", "\n"))
    b = Builder("latex-source", deadline)
    b.doc.encoding = enc
    cls = re.search(r"\\documentclass\s*(?:\[[^\]]{0,300}\])?\s*\{([^}]{1,60})\}", src)
    start = src.find("\\begin{document}")
    end = src.rfind("\\end{document}")
    preamble = src[:start] if start >= 0 else ""
    body = src[start + len("\\begin{document}"):end if end > start else len(src)] if start >= 0 else src

    pre = _Latex(None)
    pre.cls = cls.group(1).strip().lower() if cls else ""
    pre.render(preamble)            # collects \name, \email... and text shortcuts; other output is discarded
    pre.parts = []

    main = _Latex(b)
    main.root = pre
    main.render(body)
    main.flush()

    head = pre.head
    if head:
        rest = b.doc.lines
        b.doc.lines = []
        if head.get("name"):
            b.add(" ".join(head["name"]), size=26, bold=True)
        if head.get("title"):
            b.add(head["title"][0], size=12)
        for item in head.get("contact", []):
            b.add(item)
        b.doc.lines.extend(rest)
    for url, label in pre.links:
        b.link(url, label)
    b.doc.raw_chars = len(text)
    b.doc.nonprintable = count_nonprintable(text)
    if re.search(r"\\(?:write18|immediate\s*\\write|openout|openin|catcode)\b", src):
        b.flag("latex_file_commands", "low", "The LaTeX source contains file or shell commands (ignored, never run).")
    return b.finish("LaTeX source")
