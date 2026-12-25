"""
Is somebody other than the candidate talking? (WeSpeaker CAM++ speaker embeddings on onnxruntime, on this machine.)

The first seconds of the candidate's speech become the reference voice. Later speech is compared with it window by
window, and only a repeated difference is reported. Voice embeddings are biometric data: they stay in this object's
memory, are never written anywhere and go away with it.

Limits worth knowing: whoever talks during enrolment *is* the reference; two similar voices can pass; a short "yes" from
a helper is too little to judge; a loudspeaker playing the interviewer into the microphone sounds like a second person,
so the caller must pass ``speaking=False`` while the interviewer's audio is playing.
"""
from __future__ import annotations

import threading
from collections import deque

import numpy as np

from proctoring.vision import model_assets

RATE = 16_000
FRAME, SHIFT, N_FFT, N_MELS = 400, 160, 512, 80          # 25 ms frames every 10 ms (Kaldi fbank)

_sessions: dict[str, object] = {}
_lock = threading.Lock()


def _model(path: str):
    with _lock:
        if path not in _sessions:
            import onnxruntime as ort
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = opts.inter_op_num_threads = 1
            _sessions[path] = ort.InferenceSession(path, opts, providers=['CPUExecutionProvider'])
        return _sessions[path]


def _mel_bank() -> np.ndarray:
    def mel(f):
        return 1127.0 * np.log1p(np.asarray(f, np.float64) / 700.0)
    edges = np.linspace(mel(20.0), mel(RATE / 2), N_MELS + 2)
    bins = mel(np.arange(N_FFT // 2 + 1) * RATE / N_FFT)
    left, mid, right = edges[:-2, None], edges[1:-1, None], edges[2:, None]
    return np.maximum(0.0, np.minimum((bins - left) / (mid - left), (right - bins) / (right - mid))).astype(np.float32)


_BANK = _mel_bank()


def fbank(x: np.ndarray) -> np.ndarray:
    """(frames, 80) log-mel features with per-utterance mean removed, as the model was trained on. ``x`` is -1..1."""
    frames = np.lib.stride_tricks.sliding_window_view(x * 32768.0, FRAME)[::SHIFT].astype(np.float32)
    frames = frames - frames.mean(axis=1, keepdims=True)
    previous = np.concatenate([frames[:, :1], frames[:, :-1]], axis=1)
    frames = (frames - 0.97 * previous) * np.hamming(FRAME).astype(np.float32)
    power = np.abs(np.fft.rfft(frames, N_FFT)) ** 2
    feats = np.log(np.maximum(power.astype(np.float32) @ _BANK.T, np.finfo(np.float32).eps))
    return feats - feats.mean(axis=0, keepdims=True)


def _voiced(x: np.ndarray) -> np.ndarray:
    """Drop the quiet 20 ms blocks (pauses the speech detector's hangover lets through)."""
    blocks = x[:len(x) // 320 * 320].reshape(-1, 320)
    if not len(blocks):
        return x[:0]
    rms = np.sqrt((blocks ** 2).mean(axis=1))
    return blocks[rms > max(0.1 * np.percentile(rms, 95), 1e-3)].ravel()


class SpeakerCheck:
    """One per interview. ``feed`` runs a model every few seconds of speech: call it off the event loop."""

    def __init__(self, model_dir=None, *, window_s: float = 3.0, enrol_windows: int = 3, threshold: float = 0.3,
                 confirm: int = 2, recent: int = 3):
        if model_dir is None:
            from django.conf import settings
            model_dir = settings.PROCTOR['MODEL_DIR']
        path = model_assets.model_path(model_dir, 'speaker_embedder')
        if not path.exists():
            raise FileNotFoundError(f'{path} missing - run `manage.py fetch_models`')
        self._net = _model(str(path))
        self.window = int(window_s * RATE)
        self.enrol_windows = enrol_windows
        self.threshold = threshold              # cosine to the enrolled voice; below it the window is "different"
        self.confirm = confirm
        self._chunks: list[np.ndarray] = []
        self._size = 0
        self._enrol: list[np.ndarray] = []
        self._template: np.ndarray | None = None
        self._recent: deque = deque(maxlen=recent)
        self._was_speaking = False
        self.last_similarity: float | None = None

    @property
    def enrolled(self) -> bool:
        return self._template is not None

    def embed(self, x: np.ndarray) -> np.ndarray:
        e = self._net.run(None, {self._net.get_inputs()[0].name: fbank(x)[None]})[0][0]
        return e / (np.linalg.norm(e) + 1e-9)

    def feed(self, pcm16: bytes, speaking: bool) -> dict | None:
        """
        ``pcm16``: mono 16 kHz little-endian; ``speaking``: the speech detector's state for this chunk.

        Returns None, or ``{'other_voice': True, 'confidence': 0..1, 'similarity': float, 'speech_s': float}`` when
        a voice unlike the enrolled one has been heard in enough of the recent windows.
        """
        if speaking:
            x = np.frombuffer(pcm16, np.int16).astype(np.float32) / 32768.0
            self._chunks.append(x)
            self._size += len(x)
        ended, self._was_speaking = self._was_speaking and not speaking, speaking
        # a turn that ends with two thirds of a window is still worth judging; shorter is carried into the next one
        if self._size < self.window and not (ended and self.enrolled and self._size >= self.window * 2 // 3):
            return None
        audio = _voiced(np.concatenate(self._chunks))
        if len(audio) < self.window // 2:        # mostly silence: keep collecting
            self._chunks, self._size = [audio], len(audio)
            return None
        self._chunks, self._size = [], 0
        return self._judge(self.embed(audio), len(audio) / RATE)

    def _judge(self, emb: np.ndarray, speech_s: float) -> dict | None:
        if self._template is None:
            self._enrol.append(emb)
            if len(self._enrol) >= self.enrol_windows:
                pairs = [float(a @ b) for i, a in enumerate(self._enrol) for b in self._enrol[i + 1:]]
                if min(pairs, default=1.0) < self.threshold:        # two voices or noise: try again with newer speech
                    self._enrol.pop(0)
                else:
                    t = np.mean(self._enrol, axis=0)
                    self._template = t / (np.linalg.norm(t) + 1e-9)
                    self._enrol.clear()
            return None
        s = float(emb @ self._template)
        self.last_similarity = s
        self._recent.append(s)
        differing = [v for v in self._recent if v < self.threshold]
        if s >= self.threshold or len(differing) < self.confirm:
            return None
        confidence = 0.6 + 1.5 * (self.threshold - float(np.median(differing)))
        return {'other_voice': True, 'confidence': round(min(0.95, max(0.0, confidence)), 3),
                'similarity': round(s, 3), 'speech_s': round(speech_s, 1)}
