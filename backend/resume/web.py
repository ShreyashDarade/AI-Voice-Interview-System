"""HTML and Markdown resumes. Parsed as text: nothing is fetched, rendered or executed."""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import List, Optional, Set, Tuple

from .blocks import BODY_SIZE, Builder
from .extract import ExtractedDoc
from .text_utils import Deadline, count_nonprintable
from .validate import decode_text

_BLOCK = {"address", "article", "aside", "blockquote", "caption", "center", "dd", "details", "div", "dl", "dt",
          "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr",
          "li", "main", "nav", "ol", "p", "pre", "section", "summary", "table", "tbody", "thead", "tfoot", "tr", "ul"}
_DROP = {"script", "style", "template", "noscript", "svg", "iframe", "object", "embed", "canvas", "select", "title"}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_HEADING_SIZE = {"h1": 24.0, "h2": 16.0, "h3": 13.0, "h4": 12.0, "h5": 11.0, "h6": 11.0}
_HIDE_CSS = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?:px|pt|em|%)?\s*(?:;|$)|"
                       r"opacity\s*:\s*0\s*(?:;|$)", re.I)
_WHITE_CSS = re.compile(r"(?<![-\w])color\s*:\s*(?:#fff(?:fff)?\b|white\b|rgb\(\s*255\s*,\s*255\s*,\s*255)", re.I)
_MAX_STACK = 100


class _Html(HTMLParser):
    def __init__(self, b: Builder, hidden_selectors: Set[str], has_background: bool):
        super().__init__(convert_charrefs=True)
        self.b = b
        self.hidden_selectors = hidden_selectors
        self.has_background = has_background
        self.stack: List[Tuple[str, bool, bool, bool]] = []      # tag, hidden, bold, flex
        self.parts: List[Tuple[str, float, bool]] = []
        self.drop = 0
        self.size = BODY_SIZE
        self.heading = False
        self.bullet = False
        self.link: Optional[str] = None
        self.link_text = ""
        self.ticks = 0

    def flush(self) -> None:
        text = "".join(p[0] for p in self.parts)
        solid = [(len(p[0].strip()), p[1], p[2]) for p in self.parts if p[0].strip()]
        self.parts = []
        if not solid:
            return
        total = sum(n for n, _, _ in solid)
        text = re.sub(r" *\t[ \t]*", "\t", re.sub(r" {2,}", " ", text))
        self.b.add(text, size=max(s for _, s, _ in solid), heading=self.heading, bullet=self.bullet,
                   bold=sum(n for n, _, bd in solid if bd) >= 0.6 * total)
        self.bullet = False

    def handle_starttag(self, tag: str, attrs) -> None:
        self.ticks += 1
        if not self.ticks % 1000:
            self.b.deadline.check("html")
        a = dict(attrs)
        if tag in _DROP:
            if tag not in _VOID:
                self.drop += 1
            return
        if tag == "br":
            self.flush()
            return
        if tag == "a":
            self.link, self.link_text = a.get("href"), ""
        style = a.get("style") or ""
        classes = set((a.get("class") or "").split())
        hidden = ("hidden" in a or bool(_HIDE_CSS.search(style))
                  or any(f".{c}" in self.hidden_selectors for c in classes) or f"#{a.get('id')}" in self.hidden_selectors
                  or bool(_WHITE_CSS.search(style)) and not self.has_background and "background" not in style)
        parent_flex = bool(self.stack and self.stack[-1][3])
        if parent_flex and self.parts:
            self.parts.append(("\t", self.size, False))
        elif re.search(r"float\s*:\s*right", style, re.I) and self.parts:
            self.parts.append(("\t", self.size, False))
        if tag in _BLOCK and not parent_flex:
            self.flush()
        if tag in ("td", "th") and self.parts:
            self.parts.append(("\t", self.size, False))
        if tag == "li":
            self.bullet = True
        if tag in _HEADING_SIZE:
            self.size, self.heading = _HEADING_SIZE[tag], True
        bold = tag in ("b", "strong", "th", "dt") or tag in _HEADING_SIZE or bool(
            re.search(r"font-weight\s*:\s*(?:bold|[6-9]00)", style, re.I))
        if tag not in _VOID and len(self.stack) < _MAX_STACK:
            flex = bool(re.search(r"display\s*:\s*(?:inline-)?flex", style, re.I)) and "column" not in style
            self.stack.append((tag, hidden, bold, flex))

    def handle_endtag(self, tag: str) -> None:
        if tag in _DROP:
            self.drop = max(0, self.drop - 1)
            return
        if tag == "a" and self.link is not None:
            self.b.link(self.link, self.link_text)
            if self.link.lower().startswith("mailto:") and "@" not in self.link_text:
                self.parts.append((" " + self.link[7:].split("?")[0], self.size, False))
            self.link = None
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                in_flex = i > 0 and self.stack[i - 1][3]
                if (tag in _BLOCK and not in_flex) or self.stack[i][3]:
                    self.flush()
                del self.stack[i:]
                break
        if tag in _HEADING_SIZE:
            self.size, self.heading = BODY_SIZE, False

    def handle_data(self, data: str) -> None:
        self.ticks += 1
        if not self.ticks % 1000:
            self.b.deadline.check("html")
        if self.drop:
            return
        if any(s[1] for s in self.stack):
            self.b.hide(data, "css_hidden")
            return
        pre = any(s[0] == "pre" for s in self.stack)
        t = data if pre else re.sub(r"\s+", " ", data)
        if pre:
            for k, piece in enumerate(t.split("\n")):
                if k:
                    self.flush()
                self.parts.append((piece, self.size, False))
            return
        if not t.strip() and (not self.parts or (self.stack and self.stack[-1][3])):
            return
        if self.link is not None:
            self.link_text += t
        self.parts.append((t, self.size, any(s[2] for s in self.stack)))


def extract_html(data: bytes, deadline: Deadline) -> ExtractedDoc:
    text, enc = decode_text(data)
    b = Builder("html", deadline)
    css = " ".join(re.findall(r"<style[^>]{0,200}>([^<]{0,200000})", text, re.I))
    hidden: Set[str] = set()
    for selectors, body in re.findall(r"([^{}]{1,300})\{([^{}]{0,2000})\}", css):
        if _HIDE_CSS.search(body):
            hidden.update(s.strip() for s in selectors.split(",") if re.fullmatch(r"\s*[.#][\w-]+\s*", s))
    parser = _Html(b, hidden, "background" in css)
    for start in range(0, len(text), 65536):
        parser.feed(text[start:start + 65536])
        deadline.check("html")
    parser.close()
    parser.flush()
    b.doc.encoding = enc
    b.doc.nonprintable = count_nonprintable(text)
    return b.finish("HTML file")


# --------------------------------------------------------------------------- Markdown

_MD_HEAD = {1: 24.0, 2: 16.0, 3: 13.0}


def extract_markdown(data: bytes, deadline: Deadline) -> ExtractedDoc:
    text, enc = decode_text(data)
    b = Builder("markdown", deadline)
    src = text.replace("\r\n", "\n").replace("\r", "\n")

    # cut <!-- comments --> in one pass (a lazy regex rescans the file for every unclosed "<!--")
    kept, pos = [], 0
    while (start := src.find("<!--", pos)) >= 0:
        end = src.find("-->", start + 4)
        if end < 0:
            break
        kept.append(src[pos:start])
        b.hide(src[start + 4:end], "comment")
        pos = end + 3
    src = "".join(kept) + src[pos:]
    lines = src.split("\n")
    if lines and lines[0].strip() == "---":              # front matter: "name: Jane Doe"
        end = next((i for i in range(1, min(len(lines), 80)) if lines[i].strip() in ("---", "...")), 0)
        for raw in lines[1:end]:
            m = re.match(r"\s*(name|email|phone|location|title|linkedin|github)\s*:\s*['\"]?(.*?)['\"]?\s*$", raw, re.I)
            if m and m.group(2):
                b.add(m.group(2), size=24.0 if m.group(1).lower() == "name" else BODY_SIZE)
        lines = lines[end + 1:] if end else lines

    def link(m: "re.Match[str]") -> str:
        label, url = m.group(1), m.group(2)
        b.link(url, label)
        return f"{label} {url[7:]}" if url.lower().startswith("mailto:") and "@" not in label else label

    def clean(s: str) -> str:
        s = re.sub(r"!\[[^\]\n]{0,300}\]\([^)\n]{0,500}\)", "", s)
        s = re.sub(r"\[([^\]\n]{0,300})\]\(\s*<?([^)\s>]{0,500})>?(?:\s+\"[^\"\n]{0,200}\")?\s*\)", link, s)
        s = re.sub(r"<((?:https?://|mailto:)[^>\s]{1,500})>", r"\1", s)
        s = re.sub(r"<([\w.+-]+@[\w.-]+)>", r"\1", s)
        s = re.sub(r"(?i)<br\s*/?>", "\n", s)
        s = re.sub(r"</?[a-zA-Z][^<>\n]{0,300}>", "", s)
        s = re.sub(r"(\*\*|__|~~)(?=\S)(.{1,300}?)(?<=\S)\1", r"\2", s)
        s = re.sub(r"(?<![\w*])\*(?=\S)([^*\n]{1,300}?)(?<=\S)\*(?![\w*])", r"\1", s)
        s = re.sub(r"(?<!\w)_(?=\S)([^_\n]{1,300}?)(?<=\S)_(?!\w)", r"\1", s)
        s = s.replace("`", "")
        s = re.sub(r"\\([\\`*_{}\[\]()#+\-.!|&])", r"\1", s)
        return html.unescape(s).rstrip("\\")

    for i, raw in enumerate(lines):
        if not i % 500:
            deadline.check("markdown")
        s = raw.strip()[:4000]
        if not s or s.startswith(("```", "~~~")):
            b.blank()
            continue
        if re.fullmatch(r"[=\-*_ ]{3,}|\|?[\s:|-]*-{3,}[\s:|-]*\|?", s):
            continue
        setext = lines[i + 1].strip()[:200] if i + 1 < len(lines) else ""
        m = re.match(r"(#{1,6})\s+(.*?)(?:\s+#+)?$", s)
        level = len(m.group(1)) if m else (1 if re.fullmatch(r"={3,}", setext) else 2 if re.fullmatch(r"-{3,}", setext) and not s.startswith(("-", "*", "|")) else 0)
        if level:
            b.add(clean(m.group(2) if m else s), size=_MD_HEAD.get(level, 12.0), bold=True, heading=True)
            continue
        s = re.sub(r"^(?:>\s*)+", "", s)
        bullet = bool(re.match(r"[-*+]\s+", s))
        if bullet:
            s = re.sub(r"^[-*+]\s+(?:\[[ xX]\]\s*)?", "", s)
        if s.startswith("|"):
            s = "\t".join(c.strip() for c in s.strip("|").split("|") if c.strip())
        bold = bool(re.match(r"(\*\*|__)[^*_]{1,200}\1", s))
        b.add(clean(s), bold=bold, bullet=bullet)
    b.doc.encoding = enc
    b.doc.nonprintable = count_nonprintable(text)
    return b.finish("Markdown file")
