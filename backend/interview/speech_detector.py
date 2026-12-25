"""
Speech detection for the candidate's microphone (Silero VAD, MIT, on onnxruntime).

The conversation itself uses the voice model's own turn detection. This detector exists for proctoring, which must not
depend on a remote model: speech without mouth movement, and the delay before each answer.
"""
from __future__ import annotations

import threading

import numpy as np
from django.conf import settings

from proctoring.vision import model_assets

RATE = 16_000
CHUNK = 512                  # samples per inference, fixed by the model (32 ms)
CONTEXT = 64
START, STOP = 0.6, 0.35      # hysteresis
START_CHUNKS, STOP_CHUNKS = 3, 20       # ~100 ms to start, ~640 ms to stop

_session = None
_lock = threading.Lock()


def _model():
    global _session
    if _session is None:
        with _lock:
            if _session is None:
                import onnxruntime as ort
                opts = ort.SessionOptions()
                opts.intra_op_num_threads = opts.inter_op_num_threads = 1
                _session = ort.InferenceSession(str(model_assets.model_path(settings.PROCTOR['MODEL_DIR'], 'speech')), opts,
                                                providers=['CPUExecutionProvider'])
    return _session


class SpeechDetector:
    def __init__(self):
        self._net = _model()
        self._state = np.zeros((2, 1, 128), np.float32)
        self._context = np.zeros(CONTEXT, np.float32)
        self._rest = np.zeros(0, np.float32)
        self._run = 0
        self.speaking = False

    def feed(self, pcm16: bytes) -> bool | None:
        """Returns True when speech starts, False when it stops, None when nothing changed."""
        x = np.concatenate([self._rest, np.frombuffer(pcm16, np.int16).astype(np.float32) / 32768.0])
        change = None
        while x.size >= CHUNK:
            chunk, x = x[:CHUNK], x[CHUNK:]
            prob, self._state = self._net.run(None, {
                'input': np.concatenate([self._context, chunk])[None], 'state': self._state, 'sr': np.array(RATE, np.int64)})
            self._context = chunk[-CONTEXT:]
            p = float(prob[0, 0])
            towards_change = p < STOP if self.speaking else p >= START
            self._run = self._run + 1 if towards_change else 0
            if self._run >= (STOP_CHUNKS if self.speaking else START_CHUNKS):
                self.speaking, self._run = not self.speaking, 0
                change = self.speaking
        self._rest = x
        return change
