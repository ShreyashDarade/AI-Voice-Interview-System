"""Safe ingestion: type sniffing, size/page limits, zip-bomb and PDF active-content checks.

Policy (documented, deliberate):

* The *real* type is decided from the content, not the extension (for plain-text markup the
  extension settles only weak cases). A mismatching extension is only an info flag.
* PDF, DOCX, ODT, RTF, TXT, Markdown, HTML, LaTeX source, PNG and JPG are supported. Legacy
  ``.doc`` (OLE), other ZIP-based formats and binary garbage raise :class:`UnsupportedFormat`.
* ``max_bytes`` (10 MB) -> :class:`FileTooLarge`.  Pages: <= ``max_pages`` (20)
  parse normally, ``max_pages`` < n <= ``hard_max_pages`` (200) are truncated
  with a ``truncated_pages`` warning, > 200 -> :class:`TooManyPages`.
* Password protected PDFs -> :class:`EncryptedFile`.
* DOCX / ODT are ZIP containers: member count, total *actual* uncompressed size and
  per-member compression ratio are capped; violations -> :class:`MaliciousFile`.
  Members are always read through a bounded reader, never trusting the
  declared sizes in the zip header.
* PDF active content is **never executed**.  We scan the raw bytes (outside
  stream bodies), both as uploaded and as re-serialised by PDFium (which unpacks
  object streams and name escapes), for ``/JavaScript``, ``/JS``, ``/Launch``, ``/EmbeddedFile``, ``/OpenAction``, ``/AA``,
  ``/AcroForm`` and ``/XFA``.  ``/Launch`` actions, and JavaScript combined
  with an automatic trigger (``/OpenAction`` or ``/AA``) raise
  :class:`MaliciousFile`.  Every other finding is surfaced as an
  ``pdf_active_content`` integrity flag and parsing continues.
* Nothing is written to disk.
"""
from __future__ import annotations

import io
import re
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from .errors import (
    EncryptedFile,
    FileTooLarge,
    MaliciousFile,
    ResumeParseError,
    UnsupportedFormat,
)

BytesLike = Union[bytes, bytearray, memoryview, str, Path]


@dataclass
class Limits:
    max_bytes: int = 10 * 1024 * 1024
    max_pages: int = 20
    hard_max_pages: int = 200
    max_zip_members: int = 1000
    max_zip_total_bytes: int = 64 * 1024 * 1024
    max_zip_member_bytes: int = 32 * 1024 * 1024
    max_zip_ratio: float = 200.0          # per-member uncompressed/compressed
    ratio_floor_bytes: int = 1024 * 1024  # ratio only enforced above this size
    max_text_chars: int = 150_000       # extracted text beyond this is dropped (warning ``text_truncated``); 20 full pages have 80,000
    max_lines: int = 5_000
    max_line_chars: int = 4_000


@dataclass
class Sniffed:
    fmt: str                      # one of FORMATS
    data: bytes
    sha256: str
    flags: List[Dict[str, Any]] = field(default_factory=list)   # integrity flag dicts
    warnings: List[str] = field(default_factory=list)


# --------------------------------------------------------------------------- loading

def load_bytes(src: BytesLike, limits: Limits) -> bytes:
    """Read bytes from a path or accept bytes; enforce the size limit *before* reading all."""
    if isinstance(src, (bytes, bytearray, memoryview)):
        data = bytes(src)
        if len(data) > limits.max_bytes:
            raise FileTooLarge(f"file is {len(data)} bytes; limit is {limits.max_bytes}")
        return data
    if isinstance(src, (str, Path)):
        p = Path(src)
        if not p.is_file():
            raise FileNotFoundError(f"Resume file not found: {p}")
        size = p.stat().st_size
        if size > limits.max_bytes:
            raise FileTooLarge(f"file is {size} bytes; limit is {limits.max_bytes}")
        with p.open("rb") as fh:
            data = fh.read(limits.max_bytes + 1)
        if len(data) > limits.max_bytes:
            raise FileTooLarge(f"file exceeds {limits.max_bytes} bytes")
        return data
    raise TypeError("parse_resume expects a path or bytes")


_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ODT_MIME = b"application/vnd.oasis.opendocument.text"

#: accepted file extensions (without the dot) -> detected format
EXTENSIONS: Dict[str, str] = {
    "pdf": "pdf", "docx": "docx", "odt": "odt", "rtf": "rtf", "txt": "txt", "text": "txt", "md": "md",
    "markdown": "md", "html": "html", "htm": "html", "tex": "tex", "latex": "tex", "png": "png", "jpg": "jpg",
    "jpeg": "jpg",
}
FORMATS = tuple(dict.fromkeys(EXTENSIONS.values()))
SUPPORTED_EXTENSIONS = tuple(EXTENSIONS)
#: the MIME types browsers send for the accepted formats (informative: the content decides)
SUPPORTED_MIME_TYPES = (
    "application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.oasis.opendocument.text", "application/rtf", "text/rtf", "text/plain", "text/markdown",
    "text/x-markdown", "text/html", "application/x-tex", "application/x-latex", "text/x-tex", "image/png",
    "image/jpeg",
)
_ACCEPTED = "PDF, DOCX, ODT, RTF, TXT, Markdown, HTML, LaTeX, PNG or JPG"
_DOC_MESSAGE = "Legacy Word .doc files are not supported; save it as DOCX or PDF."

_TEX_STRONG = re.compile(r"(?m)^[ \t]*\\(?:documentclass\b|begin\{document\})")
_TEX_MACRO = re.compile(r"\\(?:section\*?\{|cvsection\{|cventry\b|cvevent\{|resumeSubheading\b|resumeItem\b|cvitem\{|"
                        r"begin\{(?:itemize|rSection|cventries|resume)\})")
_HTML_START = re.compile(r"(?is)\s*(?:<\?xml[^>]{0,200}>\s*)?(?:<!--.{0,2000}?-->\s*)*<(?:!doctype\s+html|html|head|body)\b")


def _classify_text(data: bytes, ext: str) -> str:
    """html / tex / md / txt, decided from the content; the extension only settles weak cases."""
    text, _ = decode_text(data)
    head = text[:200_000]
    if _HTML_START.match(head):
        return "html"
    if head.lstrip().startswith("<") and len(re.findall(r"(?i)</(?:div|p|h[1-6]|li|ul|table|span)>", head)) >= 3:
        return "html"
    if _TEX_STRONG.search(head) or len(_TEX_MACRO.findall(head)) >= 2:
        return "tex"
    if EXTENSIONS.get(ext) == "tex" and "\\" in head:
        return "tex"
    if EXTENSIONS.get(ext) == "md":
        return "md"
    headings = len(re.findall(r"(?m)^#{1,4}[ \t]+\S", head))
    if headings >= 2 or (headings and re.search(r"\*\*[^*\n]{1,80}\*\*|\]\((?:https?|mailto):", head)):
        return "md"
    return "txt"


def sniff_format(data: bytes, filename: Optional[str] = None) -> Tuple[str, List[Dict[str, Any]]]:
    """Return ``(format, flags)``; raises :class:`UnsupportedFormat`."""
    flags: List[Dict[str, Any]] = []
    if not data or not data.strip(b"\x00 \t\r\n"):
        raise ResumeParseError("file is empty")
    head = data[:2048]
    ext = Path(filename).suffix.lower().lstrip(".") if filename else ""
    if data[:5] == b"{\\rtf" or data[:8].lstrip(b"\xef\xbb\xbf \t\r\n")[:5] == b"{\\rtf":
        fmt = "rtf"
    elif b"%PDF-" in head[:1024]:
        fmt = "pdf"
    elif data[:4] == b"PK\x03\x04" or data[:4] == b"PK\x05\x06":
        fmt = _classify_zip(data)
    elif data[:8] == _OLE_MAGIC:
        if "EncryptedPackage".encode("utf-16-le") in data:
            raise EncryptedFile("The Word document is password protected; save it without a password.")
        raise UnsupportedFormat(_DOC_MESSAGE)
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        fmt = "png"
    elif data[:3] == b"\xff\xd8\xff":
        fmt = "jpg"
    elif data[:4] in (b"GIF8", b"II*\x00", b"MM\x00*"):
        raise UnsupportedFormat(f"This image type is not supported; upload a {_ACCEPTED} resume.")
    elif data[:4] == b"\x7fELF" or (data[:2] == b"MZ" and b"\x00" in data[:256]):
        raise UnsupportedFormat("Executable content is not a resume.")
    else:
        fmt = _classify_text(data, ext)         # also rejects binary data
    same_family = fmt in ("txt", "md", "tex", "html") and EXTENSIONS.get(ext) == "txt"
    if ext and (ext == "doc" or ext in EXTENSIONS) and EXTENSIONS.get(ext) != fmt and not same_family:
        flags.append(
            {
                "code": "extension_mismatch",
                "severity": "info",
                "message": f"File extension '.{ext}' does not match detected content type '{fmt}'.",
                "details": {"extension": ext, "detected": fmt},
            }
        )
    return fmt, flags


def _classify_zip(data: bytes) -> str:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, NotImplementedError, OSError, EOFError, zipfile.LargeZipFile) as exc:
        raise UnsupportedFormat(f"corrupt zip container: {exc}") from exc
    with zf:
        names = set(zf.namelist()[:5000])
        if "word/document.xml" in names:
            return "docx"
        if "content.xml" in names and "mimetype" in names:
            try:
                with zf.open("mimetype") as fh:
                    mime = fh.read(100).strip()
            except Exception as exc:
                raise UnsupportedFormat("corrupt OpenDocument container") from exc
            if mime.startswith(_ODT_MIME):
                return "odt"
    if any(n.startswith(("xl/", "ppt/")) for n in names) or "content.xml" in names:
        raise UnsupportedFormat(f"Spreadsheets and presentations are not resumes; upload a {_ACCEPTED} file.")
    raise UnsupportedFormat("ZIP archives are not supported as resumes.")


# --------------------------------------------------------------------------- text

def decode_text(data: bytes) -> Tuple[str, str]:
    """Decode a text resume; returns ``(text, encoding)``. Rejects binary data."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace"), "utf-8-sig"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            return data.decode("utf-16", errors="replace"), "utf-16"
    # BOM-less UTF-16: alternating NULs
    if len(data) >= 4 and b"\x00" in data[:200]:
        even_nul = data[0::2].count(0)
        odd_nul = data[1::2].count(0)
        half = len(data) / 2
        if odd_nul > 0.8 * half and even_nul < 0.05 * half:
            return data.decode("utf-16-le", errors="replace"), "utf-16-le"
        if even_nul > 0.8 * half and odd_nul < 0.05 * half:
            return data.decode("utf-16-be", errors="replace"), "utf-16-be"
    if b"\x00" in data:
        raise UnsupportedFormat("File contains NUL bytes and does not look like a text resume.")
    sample = data[:65536]
    ctrl = sum(1 for b in sample if b < 9 or (13 < b < 32 and b != 27) or b == 127)
    if sample and ctrl / len(sample) > 0.02:
        raise UnsupportedFormat("File looks like binary data, not a text resume.")
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1252"), "cp1252"
    except UnicodeDecodeError:
        return data.decode("latin-1"), "latin-1"


# --------------------------------------------------------------------------- DOCX zip

def check_zip(data: bytes, limits: Limits) -> None:
    """Raise :class:`MaliciousFile` for zip bombs / absurd containers."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, NotImplementedError, OSError, EOFError, zipfile.LargeZipFile) as exc:
        raise UnsupportedFormat(f"corrupt document container: {exc}") from exc
    with zf:
        infos = zf.infolist()
        if len(infos) > limits.max_zip_members:
            raise MaliciousFile(f"Document has {len(infos)} members (limit {limits.max_zip_members}).")
        total = 0
        for zi in infos:
            if zi.filename.startswith("/") or ".." in Path(zi.filename).parts:
                raise MaliciousFile(f"Document member with suspicious path: {zi.filename[:80]!r}")
            total += zi.file_size
            if zi.file_size > limits.max_zip_member_bytes:
                raise MaliciousFile(f"Document member '{zi.filename[:60]}' is too large when uncompressed.")
            if zi.file_size > limits.ratio_floor_bytes:
                ratio = zi.file_size / max(zi.compress_size, 1)
                if ratio > limits.max_zip_ratio:
                    raise MaliciousFile(
                        f"Document member '{zi.filename[:60]}' has a compression ratio of {ratio:.0f}:1 (zip bomb?)."
                    )
        if total > limits.max_zip_total_bytes:
            raise MaliciousFile("Document total uncompressed size exceeds the limit (zip bomb?).")


def safe_read_member(zf: zipfile.ZipFile, name: str, limits: Limits) -> bytes:
    """Read a zip member with a hard cap on *actual* decompressed bytes."""
    cap = limits.max_zip_member_bytes
    out = bytearray()
    try:
        with zf.open(name) as fh:
            while True:
                chunk = fh.read(1 << 16)
                if not chunk:
                    break
                out += chunk
                if len(out) > cap:
                    raise MaliciousFile(f"Document member '{name[:60]}' exceeds the decompressed size cap.")
    except KeyError:
        raise
    except MaliciousFile:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, OSError, zipfile.LargeZipFile) as exc:
        raise ResumeParseError(f"corrupt Document member '{name[:60]}': {str(exc)[:80]}") from exc
    return bytes(out)


# --------------------------------------------------------------------------- PDF scan

#: not the "stream" in "endstream": otherwise a stream that contains that word would hide the objects after it
_STREAM_RE = re.compile(rb"(?<!end)stream\r?\n.*?endstream", re.S)
_NAME_PATTERNS = {
    "JavaScript": re.compile(rb"/JavaScript(?![A-Za-z0-9#])"),
    "JS": re.compile(rb"/JS(?![A-Za-z0-9#])"),
    "Launch": re.compile(rb"/Launch(?![A-Za-z0-9#])"),
    "EmbeddedFile": re.compile(rb"/EmbeddedFiles?(?![A-Za-z0-9#])"),
    "OpenAction": re.compile(rb"/OpenAction(?![A-Za-z0-9#])"),
    "AA": re.compile(rb"/AA(?![A-Za-z0-9#])"),
    "AcroForm": re.compile(rb"/AcroForm(?![A-Za-z0-9#])"),
    "XFA": re.compile(rb"/XFA(?![A-Za-z0-9#])"),
    "RichMedia": re.compile(rb"/RichMedia(?![A-Za-z0-9#])"),
    "SubmitForm": re.compile(rb"/SubmitForm(?![A-Za-z0-9#])"),
}


def scan_pdf_raw(data: bytes) -> Dict[str, int]:
    """Count active-content name tokens in the *non-stream* part of the file."""
    stripped = _STREAM_RE.sub(b"", data)
    return {k: len(p.findall(stripped)) for k, p in _NAME_PATTERNS.items()}


def evaluate_pdf_active_content(merged: Dict[str, int]) -> Tuple[Optional[str], List[Dict[str, Any]]]:
    """Judge the token counts; returns ``(fatal_reason|None, flags)``."""
    has_js = merged["JavaScript"] > 0 or merged["JS"] > 0
    auto = merged["OpenAction"] > 0 or merged["AA"] > 0
    fatal: Optional[str] = None
    if merged["Launch"] > 0:
        fatal = "PDF contains a /Launch action (can start external programs)."
    elif has_js and auto:
        fatal = "PDF contains JavaScript wired to an automatic trigger (/OpenAction or /AA)."
    present = {k: v for k, v in merged.items() if v}
    flags: List[Dict[str, Any]] = []
    interesting = {k: v for k, v in present.items() if k not in ("AcroForm",)}
    if interesting or present.get("AcroForm"):
        if merged["Launch"] or (has_js and auto):
            sev = "high"
        elif has_js or merged["EmbeddedFile"] or merged["RichMedia"] or merged["SubmitForm"]:
            sev = "medium"
        elif merged["XFA"] or merged["OpenAction"] or merged["AA"]:
            sev = "low"
        else:
            sev = "info"
        flags.append(
            {
                "code": "pdf_active_content",
                "severity": sev,
                "message": "PDF contains active or embedded content (not executed): " + ", ".join(sorted(present)) + ".",
                "details": {"tokens": present},
            }
        )
    return fatal, flags


# --------------------------------------------------------------------------- entry point

def sniff_and_validate(src: BytesLike, filename: Optional[str], limits: Limits) -> Sniffed:
    import hashlib

    if filename is None and isinstance(src, (str, Path)):
        filename = Path(src).name
    data = load_bytes(src, limits)
    fmt, flags = sniff_format(data, filename)
    sha = hashlib.sha256(data).hexdigest()
    out = Sniffed(fmt=fmt, data=data, sha256=sha, flags=flags)
    if fmt in ("docx", "odt"):
        check_zip(data, limits)
    return out
