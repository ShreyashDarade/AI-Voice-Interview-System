"""
Passive face liveness: does this face look like a live person, or like a printed photo / a screen held to the camera?

MiniFASNet V2-SE of facenox/face-antispoof-onnx (Apache-2.0, maintained, weights of 2026). It is a weak, single-frame classifier: it misses
good attacks and rejects some genuine webcams. Only repeated agreement over many seconds is worth anything, and even that
is a reason for a person to look, never proof.
"""
from __future__ import annotations

import numpy as np

SIZE = 128
CONTEXT = 1.9            # the crop is this many times the landmark box; best of the values tried on our sample clips
MIN_FACE_PX = 80         # smaller faces are not judged


def crop(img: np.ndarray, bbox: tuple[float, float, float, float]) -> np.ndarray:
    """A square around the face. Where it leaves the picture, the picture is mirrored, as in training."""
    import cv2
    h, w = img.shape[:2]
    x0, y0, x1, y1 = bbox[0] * w, bbox[1] * h, bbox[2] * w, bbox[3] * h
    side = max(x1 - x0, y1 - y0) * CONTEXT
    left, top, side = int((x0 + x1 - side) / 2), int((y0 + y1 - side) / 2), int(side)
    part = img[max(0, top):min(h, top + side), max(0, left):min(w, left + side)]
    part = cv2.copyMakeBorder(part, max(0, -top), max(0, top + side - h), max(0, -left), max(0, left + side - w), cv2.BORDER_REFLECT_101)
    return cv2.resize(part, (SIZE, SIZE), interpolation=cv2.INTER_AREA if side > SIZE else cv2.INTER_LANCZOS4)


class LivenessModel:
    def __init__(self, path):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = opts.inter_op_num_threads = 1
        self._net = ort.InferenceSession(str(path), opts, providers=['CPUExecutionProvider'])

    def score(self, img: np.ndarray, bbox) -> float | None:
        """Probability (0..1) that the face in the normalised ``bbox`` of a BGR image is live; None if too small."""
        if (bbox[2] - bbox[0]) * img.shape[1] < MIN_FACE_PX:
            return None
        x = crop(img, bbox)[:, :, ::-1].astype(np.float32).transpose(2, 0, 1)[None] / 255
        real, fake = self._net.run(None, {self._net.get_inputs()[0].name: x})[0][0]
        return float(1 / (1 + np.exp(fake - real)))
