"""
Things in view: RF-DETR Nano (Roboflow, Apache-2.0, weights of 2026, trained on COCO), reduced to 8 bits.

One network is shared by all sessions of a process; onnxruntime allows parallel calls. The picture is squeezed to a square, as in training.
"""
from __future__ import annotations

import os

import numpy as np

SIZE = 384
#: COCO category id -> name, for what the checks use
LABELS = {1: 'person', 72: 'tv', 73: 'laptop', 74: 'mouse', 75: 'remote', 76: 'keyboard', 77: 'cell phone', 84: 'book'}
MIN_SCORE = 0.3
_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
_STD = np.array([0.229, 0.224, 0.225], np.float32)


class ObjectModel:
    def __init__(self, path, threads: int | None = None):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads or min(2, os.cpu_count() or 1)         # more did not make it faster
        opts.inter_op_num_threads = 1
        opts.add_session_config_entry('session.intra_op.allow_spinning', '0')       # idle threads must not hold the processor
        self._net = ort.InferenceSession(str(path), opts, providers=['CPUExecutionProvider'])

    def detect(self, img: np.ndarray) -> list[tuple[str, float, tuple[float, float, float, float]]]:
        """(name, score, (x0, y0, x1, y1) as shares of the picture) for a BGR image. Each object gets its one most likely name."""
        import cv2
        h, w = img.shape[:2]
        x = cv2.cvtColor(cv2.resize(img, (SIZE, SIZE), interpolation=cv2.INTER_AREA if min(h, w) > SIZE else cv2.INTER_LINEAR), cv2.COLOR_BGR2RGB)
        x = ((x.astype(np.float32) / 255 - _MEAN) / _STD).transpose(2, 0, 1)[None]
        boxes, logits = self._net.run(['dets', 'labels'], {'input': x})
        scores = 1 / (1 + np.exp(-logits[0]))
        kinds = scores.argmax(1)
        found = []
        for i in np.flatnonzero(scores.max(1) >= MIN_SCORE):
            if name := LABELS.get(int(kinds[i])):
                cx, cy, bw, bh = boxes[0, i]
                found.append((name, float(scores[i, kinds[i]]), tuple(float(v) for v in np.clip((cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2), 0, 1))))
        return sorted(found, key=lambda f: -f[1])
