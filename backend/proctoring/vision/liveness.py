"""
Passive face liveness: does this face crop look like a live person, or like a printed photo / a screen held to the camera?

Two MiniFASNet networks from Silent-Face-Anti-Spoofing (Apache-2.0), each looking at a different amount of context
around the face; their probabilities are averaged. It is a weak, single-frame classifier trained on the authors' own
capture setup: it misses good attacks and it rejects some genuine webcams. Only repeated agreement over many seconds
is worth anything, and even that is a reason for a person to look, never proof.
"""
from __future__ import annotations

import numpy as np

SIZE = 80
MODELS = (('liveness_context_27', 2.7), ('liveness_context_40', 4.0))     # model_assets key -> crop scale
MIN_FACE_PX = 80                                                          # smaller faces are not judged
_REAL = 1                                                                 # index of the "live" class


def crop(img: np.ndarray, bbox: tuple[float, float, float, float], scale: float) -> np.ndarray:
    """The square-ish context crop the networks were trained on: the face box enlarged by ``scale``, shifted (not cut)
    where it would leave the image."""
    import cv2
    h, w = img.shape[:2]
    x0, y0, bw, bh = bbox[0] * w, bbox[1] * h, (bbox[2] - bbox[0]) * w, (bbox[3] - bbox[1]) * h
    scale = min((h - 1) / bh, (w - 1) / bw, scale)
    nw, nh = bw * scale, bh * scale
    cx, cy = x0 + bw / 2, y0 + bh / 2
    left = min(max(cx - nw / 2, 0), w - 1 - nw)
    top = min(max(cy - nh / 2, 0), h - 1 - nh)
    part = img[int(top):int(top + nh) + 1, int(left):int(left + nw) + 1]
    return cv2.resize(part, (SIZE, SIZE))


class LivenessModel:
    def __init__(self, paths):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = opts.inter_op_num_threads = 1
        self._nets = [(ort.InferenceSession(str(p), opts, providers=['CPUExecutionProvider']), scale)
                      for p, (_, scale) in zip(paths, MODELS)]

    def score(self, img: np.ndarray, bbox) -> float | None:
        """Probability (0..1) that the face in the normalised ``bbox`` of a BGR image is live; None if too small."""
        if (bbox[2] - bbox[0]) * img.shape[1] < MIN_FACE_PX:
            return None
        total = 0.0
        for net, scale in self._nets:
            x = crop(img, bbox, scale).astype(np.float32).transpose(2, 0, 1)[None]      # BGR, 0..255, as trained
            z = net.run(None, {net.get_inputs()[0].name: x})[0][0]
            e = np.exp(z - z.max())
            total += float(e[_REAL] / e.sum())
        return total / len(self._nets)
