"""Pictures of a resume's pages, for a reader that looks at the layout. Made in the isolated worker, like everything else."""
from __future__ import annotations

import io
from typing import List

from . import pdf

MAX_PAGES = 3
WIDTH = 1100


def page_images(data: bytes, kind: str) -> List[bytes]:
    """JPEG pictures of the first pages of a PDF, or of an uploaded photo. Empty for formats without a fixed layout."""
    from PIL import Image

    if kind == "pdf":
        with pdf.open_document(data) as (doc, _):
            raw = [pdf.render_png(doc, i, dpi=130) for i in range(min(MAX_PAGES, pdf.page_count(doc)))]
    elif kind in ("png", "jpg"):
        raw = [data]
    else:
        return []
    out = []
    for picture in raw:
        with Image.open(io.BytesIO(picture)) as im:
            im = im.convert("RGB")
            if im.width > WIDTH:
                im = im.resize((WIDTH, round(im.height * WIDTH / im.width)))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=82)
            out.append(buf.getvalue())
    return out
