"""Safe, bounded image decoding + cheap image statistics."""
from __future__ import annotations

import numpy as np

MAX_JPEG_BYTES = 600_000
MAX_DIM = 4096
TARGET_WIDTH = 640
MAX_SCANS = 20              # progressive cameras and browsers write about 10; every scan costs a pass over the whole picture


class BadFrame(ValueError):
    pass


def jpeg_dimensions(data: bytes) -> tuple[int, int]:
    """Read (w, h) from JPEG SOF without decoding -> decompression-bomb guard.

    Strict on purpose: a decoder skips bytes that do not belong between two segments, and whoever knows how can make it read another
    size than we did. Cameras and browsers write no such bytes, so a file that has them is refused."""
    if data[:3] != b'\xff\xd8\xff':
        raise BadFrame('not a JPEG')
    i, n = 2, len(data)
    while i + 9 <= n:
        if data[i] != 0xFF:
            raise BadFrame('bytes outside a segment')
        marker = data[i + 1]
        if marker == 0xFF:                                       # padding
            i += 1
            continue
        if marker < 0xC0 or 0xD0 <= marker <= 0xDA:              # stuffed zero, stand-alone marker or pixels before the size is known
            raise BadFrame('no size before the picture data')
        seg_len = int.from_bytes(data[i + 2:i + 4], 'big')
        if seg_len < 2:
            raise BadFrame('broken segment')
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            return int.from_bytes(data[i + 7:i + 9], 'big'), int.from_bytes(data[i + 5:i + 7], 'big')
        i += 2 + seg_len
    raise BadFrame('no SOF marker')


def _check_scans(data: bytes) -> None:
    """Count the scans as the decoder finds them: segments are skipped by their length (an embedded thumbnail does not count), and in
    pixel data a marker is any FF that is not followed by 00 or a restart number."""
    i, n, scans = 2, len(data), 0
    while (i := data.find(0xFF, i)) >= 0 and i + 1 < n:
        marker = data[i + 1]
        if marker == 0xFF:
            i += 1
        elif marker <= 0x01 or 0xD0 <= marker <= 0xD8:
            i += 2
        elif marker == 0xD9:                                     # end of the picture: nothing after it is decoded
            return
        else:
            scans += marker == 0xDA
            if scans > MAX_SCANS:
                raise BadFrame('too many scans')
            i += 2 + int.from_bytes(data[i + 2:i + 4], 'big')


def check_size(data: bytes, max_side: int = MAX_DIM, max_pixels: int = MAX_DIM * MAX_DIM) -> tuple[int, int]:
    """Every picture from outside passes here before anything decodes it."""
    w, h = jpeg_dimensions(data)
    if min(w, h) < 64 or max(w, h) > max_side or w * h > max_pixels or max(w, h) > 8 * min(w, h):
        raise BadFrame(f'unsupported picture size {w}x{h}')
    _check_scans(data)
    return w, h


def decode_checked(data: bytes, max_side: int = MAX_DIM, max_pixels: int = MAX_DIM * MAX_DIM) -> np.ndarray:
    import cv2
    w, h = check_size(data, max_side, max_pixels)
    try:
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    except cv2.error:
        img = None
    if img is None or {img.shape[0], img.shape[1]} != {w, h}:    # either way round: the decoder turns pictures as their header says
        raise BadFrame('corrupt JPEG')
    return img


def decode_jpeg(data: bytes, target_width: int = TARGET_WIDTH) -> np.ndarray:
    import cv2
    if len(data) > MAX_JPEG_BYTES:
        raise BadFrame('frame too large')
    img = decode_checked(data)
    if img.shape[1] > target_width:
        scale = target_width / img.shape[1]
        img = cv2.resize(img, (target_width, max(1, int(img.shape[0] * scale))), interpolation=cv2.INTER_AREA)
    return img


def frame_stats(img: np.ndarray) -> dict:
    import cv2
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (160, max(1, int(160 * gray.shape[0] / gray.shape[1]))), interpolation=cv2.INTER_AREA)
    lap = cv2.Laplacian(small, cv2.CV_64F)
    return {
        'width': int(img.shape[1]), 'height': int(img.shape[0]),
        'brightness': float(gray.mean()), 'contrast': float(gray.std()),
        'sharpness': float(lap.var()),
    }


def thumbnail(img: np.ndarray, size: int = 24) -> np.ndarray:
    import cv2
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, (size, size), interpolation=cv2.INTER_AREA).astype(np.float32)
