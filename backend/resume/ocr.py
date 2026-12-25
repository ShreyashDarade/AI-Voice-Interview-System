"""OCR (Tesseract) for image uploads and scanned PDF pages, keeping word positions.

Word boxes go through the same column detection and reading order as PDF text.
"""
from __future__ import annotations

import io
import os
import re
import shutil
import statistics
from typing import Dict, List, Tuple

from . import pdf
from .errors import EmptyResume, FileTooLarge, ParseTimeout, ResumeParseError
from .extract import ExtractedDoc, Line, order_page, reflow_pdf_lines
from .text_utils import Deadline

MAX_PIXELS = 40_000_000
_PAGE_WIDTH = 612.0                 # coordinates are scaled to a US-letter page width


def engine():
    """The ``pytesseract`` module wired to a binary, or ``None``."""
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore  # noqa: F401
    except ImportError:
        return None
    cmd = os.environ.get("TESSERACT_CMD")
    if not cmd and not shutil.which(pytesseract.pytesseract.tesseract_cmd):
        cmd = next((p for p in (r"C:\Program Files\Tesseract-OCR\tesseract.exe", "/opt/homebrew/bin/tesseract")
                    if os.path.isfile(p)), None)
    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd
    try:
        pytesseract.get_tesseract_version()
    except Exception:
        return None
    return pytesseract


def image_lines(tess, image, page: int, deadline: Deadline) -> List[Line]:
    """OCR one PIL image into positioned lines (reading order)."""
    rem = deadline.remaining()
    if rem < 1:
        raise ParseTimeout("time budget exhausted before OCR")
    try:
        data = tess.image_to_data(image, output_type=tess.Output.DICT,
                                  timeout=0 if rem == float("inf") else int(rem))
    except RuntimeError as exc:                          # pytesseract signals its timeout this way
        raise ParseTimeout("OCR exceeded the time budget") from exc
    scale = _PAGE_WIDTH / max(image.width, 1)
    rows: Dict[Tuple[int, int, int], list] = {}
    for i, word in enumerate(data["text"]):
        if not word.strip() or float(data["conf"][i]) < 20:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        rows.setdefault(key, []).append(
            (data["left"][i] * scale, data["top"][i] * scale, data["width"][i] * scale, data["height"][i] * scale, word.strip()))
    segments: List[pdf.Segment] = []
    for words in rows.values():
        words.sort()
        height = statistics.median(w[3] for w in words)
        groups = [[words[0]]]
        for w in words[1:]:
            prev = groups[-1][-1]
            if w[0] - (prev[0] + prev[2]) > 2.2 * height:       # a wide gap: another column
                groups.append([w])
            else:
                groups[-1].append(w)
        for g in groups:
            text = " ".join(w[4] for w in g)
            # list markers are often read as a lone "e", "o", "«" or "¢"
            text = re.sub(r"^(?:[eo¢«*°]|\(e\))\s+(?=[A-Z])", "• ", text)
            x0, y0 = g[0][0], min(w[1] for w in g)
            x1, y1 = g[-1][0] + g[-1][2], max(w[1] + w[3] for w in g)
            segments.append(pdf.Segment(x0=x0, y0=y0, x1=x1, y1=y1, text=text, size=round(height * 1.2),
                                        bold=False, color=0, chars=len(text.replace(" ", ""))))
    lines = order_page(segments, page, _PAGE_WIDTH, image.height * scale)
    for ln in lines:
        ln.source = "ocr"
    return reflow_pdf_lines(lines)


def extract_image(data: bytes, deadline: Deadline, ocr: bool = True) -> ExtractedDoc:
    from PIL import Image, ImageOps

    try:
        image = Image.open(io.BytesIO(data), formats=("PNG", "JPEG"))
        if image.width * image.height > MAX_PIXELS:
            raise FileTooLarge(f"image is {image.width}x{image.height}; the limit is {MAX_PIXELS // 1_000_000} megapixels")
        image = ImageOps.exif_transpose(image)
        if image.mode in ("RGBA", "LA", "P"):
            image = image.convert("RGBA")
            flat = Image.new("RGBA", image.size, (255, 255, 255, 255))
            flat.alpha_composite(image)
            image = flat
        image = image.convert("L")
    except FileTooLarge:
        raise
    except Exception as exc:                             # truncated / corrupt / decompression bomb
        raise ResumeParseError(f"corrupt image: {type(exc).__name__}") from exc
    tess = engine() if ocr else None
    if tess is None:
        raise EmptyResume("This image needs OCR, which is not available; upload a PDF or DOCX instead.")
    longest = max(image.size)
    factor = 2400 / longest if longest < 2000 else 3500 / longest if longest > 4000 else 1
    if factor != 1:
        image = image.resize((max(1, round(image.width * factor)), max(1, round(image.height * factor))))
    doc = ExtractedDoc(method="ocr", pages=1, ocr_used=True)
    doc.lines = image_lines(tess, image, 1, deadline)
    doc.raw_chars = sum(len(ln.text) for ln in doc.lines)
    if doc.raw_chars < 30:
        raise EmptyResume("OCR found no readable text in the image")
    return doc
