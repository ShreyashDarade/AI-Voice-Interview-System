"""
Does an ID document agree with the person in front of the camera and with the name we expect?

This compares; it does **not** judge authenticity. A forged, altered or borrowed document, or a photo of a screen
showing one, passes if the face and the name agree. Whether a document is genuine needs a person or a specialised
verification service. The text read from the document is used only for the name comparison and is never returned,
logged or kept (pytesseract's own temporary files are deleted as soon as it has read them).
"""
from __future__ import annotations

import logging
import threading
import unicodedata

import numpy as np

from . import model_assets
from .image_decoding import BadFrame, decode_checked

logger = logging.getLogger(__name__)

MAX_BYTES = 8_000_000
MAX_SIDE = 2000
MATCH = 0.363           # SFace cosine at or above this: same person (OpenCV's published threshold)
MISMATCH = 0.20         # below this: a different face; between the two a person has to look
NAME_OK, NAME_NO = 85, 60
# what a reader of print takes for one another. Not a/o: Wang and Wong are two people
OCR_ALIKE = (('i', 'l'), ('c', 'e'), ('o', 'q'), ('u', 'v'), ('rn', 'm'), ('vv', 'w'), ('cl', 'd'))

_worker = None
_lock = threading.Lock()        # MediaPipe task objects are not thread-safe, and this is a rare, one-off check


def _models(model_dir):
    global _worker
    if _worker is None:
        if not (model_assets.verify(model_dir, 'face_landmarker') and model_assets.verify(model_dir, 'face_embedder')):
            return None
        from .feature_extractor import _Worker
        _worker = _Worker(model_dir, use_embedding=True, use_liveness=False)
    return _worker


def _decode(data: bytes) -> np.ndarray | None:
    import cv2
    if not data or len(data) > MAX_BYTES:
        return None
    try:
        img = decode_checked(data, max_side=9000, max_pixels=40_000_000)
    except BadFrame:
        return None
    if max(img.shape[:2]) > MAX_SIDE:
        s = MAX_SIDE / max(img.shape[:2])
        img = cv2.resize(img, (int(img.shape[1] * s), int(img.shape[0] * s)), interpolation=cv2.INTER_AREA)
    return img


def _faces(worker, img):
    from .feature_extractor import VisionExtractor
    import cv2
    rgb = np.ascontiguousarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    res = worker.landmarker.detect(worker.mp.Image(image_format=worker.mp.ImageFormat.SRGB, data=rgb))
    faces = [VisionExtractor._face(res, i, img.shape) for i in range(len(res.face_landmarks))]
    return sorted(faces, key=lambda f: f.area, reverse=True)


def _document_face(worker, img):
    """The portrait on a card is small, and the face finder only sees large faces: search ever smaller tiles."""
    from .feature_extractor import VisionExtractor
    h, w = img.shape[:2]
    for n in (1, 2, 3, 4):
        side_w, side_h = w if n == 1 else int(w * 1.5 / n), h if n == 1 else int(h * 1.5 / n)
        side_w, side_h = min(side_w, w), min(side_h, h)
        best = None
        for top in np.linspace(0, h - side_h, n).astype(int):
            for left in np.linspace(0, w - side_w, n).astype(int):
                tile = img[top:top + side_h, left:left + side_w]
                faces = _faces(worker, tile)
                if faces:
                    size = faces[0].area * tile.shape[0] * tile.shape[1]
                    if best is None or size > best[0]:
                        best = (size, tile, faces[0])
        if best:
            return VisionExtractor._embed(worker.recognizer, best[1], best[2])
    return None


def _words(text: str) -> list[str]:
    plain = ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c)).casefold()
    return ''.join(c if c.isalpha() else ' ' for c in plain).split()      # also splits the "<<" of a passport's MRZ


def _read(img) -> list[str] | None:
    """Words on the document, or None when no OCR engine is installed."""
    import cv2
    from resume.ocr import engine
    tess = engine()
    if tess is None:
        return None
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if gray.shape[1] < 1600:
        s = 1600 / gray.shape[1]
        gray = cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC)
    words: list[str] = []
    for mode in (3, 11):            # automatic layout, then scattered text: cards defeat one or the other
        try:
            words += _words(tess.image_to_string(gray, config=f'--psm {mode}', timeout=20))
        except RuntimeError:
            logger.warning('ID document OCR timed out')
    return words


def _misread(a: str, b: str) -> bool:
    """``b`` is ``a`` with exactly one such confusion."""
    for pair in OCR_ALIKE:
        for x, y in (pair, pair[::-1]):
            if any(a.startswith(x, i) and a[:i] + y + a[i + len(x):] == b for i in range(len(a))):
                return True
    return False


def name_score(expected: str, words: list[str]) -> int:
    """0..100: how well every part of the expected name is found among the words, in any order."""
    from rapidfuzz import fuzz
    parts = [p for p in _words(expected) if len(p) > 1]
    if not parts or not words:
        return 0
    found = {w for w in words if len(w) > 1}
    total, missing = 0.0, False
    for p in parts:
        if p in found:
            best = 100.0
        elif len(p) > 4:
            best = max((fuzz.ratio(p, w) for w in found), default=0.0)
        else:               # short names must be exact or misread once: "lee" is one letter from half the dictionary
            best = 90.0 if any(_misread(p, w) for w in found) else 0.0
        total += best * len(p)
        missing |= best < 70
    score = int(round(total / sum(len(p) for p in parts)))
    return min(score, NAME_OK - 1) if missing else score          # "Christopher Smith" is not "Christopher Ng": a person decides


def check_id_document(document_jpeg: bytes, face_jpeg: bytes, expected_name: str, *, model_dir=None) -> dict:
    """
    Compare a photographed ID document with a live camera still and the expected name.

    Does **not** judge whether the document is genuine. Returns ``face_match`` and ``name_match`` as True, False or
    None (could not tell: a person should look), ``similarity`` (face cosine), ``name_score`` (0..100), ``readable``
    and ``problems`` (codes). Takes a second or two of CPU: call it off the event loop.
    """
    out = {'face_match': None, 'similarity': None, 'name_match': None, 'name_score': 0, 'readable': False,
           'problems': []}
    problems: list[str] = out['problems']
    doc = _decode(document_jpeg)
    if doc is None:
        problems.append('bad_document_image')
        return out

    if model_dir is None:
        from django.conf import settings
        model_dir = settings.PROCTOR['MODEL_DIR']
    live_img = _decode(face_jpeg)
    with _lock:
        worker = _models(model_dir)
        if worker is None:
            problems.append('face_model_unavailable')
        else:
            doc_emb = _document_face(worker, doc)
            live = _faces(worker, live_img) if live_img is not None else []
            if doc_emb is None:
                problems.append('no_face_on_document')
            if live_img is None:
                problems.append('bad_face_image')
            elif not live:
                problems.append('no_live_face')
            elif len(live) > 1 and live[1].area >= 0.25 * live[0].area:
                problems.append('multiple_live_faces')
                live = []
            live_emb = None
            if live and doc_emb is not None:
                from .feature_extractor import VisionExtractor
                live_emb = VisionExtractor._embed(worker.recognizer, live_img, live[0])
            if live_emb is not None:
                out['live_embedding'] = [round(float(v), 6) for v in live_emb]
                s = float(np.dot(doc_emb, live_emb))
                out['similarity'] = round(s, 3)
                out['face_match'] = True if s >= MATCH else False if s < MISMATCH else None
                if out['face_match'] is None:
                    problems.append('face_inconclusive')
                elif not out['face_match']:
                    problems.append('face_mismatch')

    words = _read(doc)
    if words is None:
        problems.append('ocr_unavailable')
        return out
    out['readable'] = sum(len(w) >= 3 for w in words) >= 4
    parts = [p for p in _words(expected_name or '') if len(p) > 1]
    if not parts:
        problems.append('no_expected_name')
    elif any(ord(c) > 0x24F for p in parts for c in p):
        problems.append('name_script_not_supported')            # only the English OCR model is used
    else:
        out['name_score'] = name_score(expected_name, words)
        if out['name_score'] >= NAME_OK:
            out['name_match'] = True
        elif out['readable']:
            out['name_match'] = False if out['name_score'] < NAME_NO else None
            problems.append('name_not_found' if out['name_match'] is False else 'name_inconclusive')
    if not out['readable']:
        problems.append('text_unreadable')
    return out
