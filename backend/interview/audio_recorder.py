"""
Records both sides of the conversation as the candidate heard it (Ogg Opus, candidate left, interviewer right).

The microphone arrives in real time and is the clock. The model produces speech faster than real time, so its audio
waits in a buffer that drains at playback speed and is cut when the candidate interrupts.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
import time

import numpy as np
import soundfile as sf
import soxr

RATE = 24_000
MIC_RATE = 16_000
MAX_AHEAD_S = 180


class Recorder:
    def __init__(self):
        fd, self.path = tempfile.mkstemp(prefix='interview-', suffix='.ogg')
        os.close(fd)
        self._out = sf.SoundFile(self.path, 'w', samplerate=RATE, channels=2, format='OGG', subtype='OPUS')
        self._up = soxr.ResampleStream(MIC_RATE, RATE, 1, dtype='float32')
        self._ai = np.zeros(0, np.float32)
        self._t0 = time.monotonic()
        self.frames = 0

    @property
    def playing_for(self) -> float:
        """Seconds of interviewer audio the candidate has not heard yet."""
        return self._ai.size / RATE

    def interviewer(self, pcm16: bytes) -> None:
        if self._ai.size > MAX_AHEAD_S * RATE:
            return                                 # nobody listens to minutes of speech in advance; without a microphone it would only grow
        self._ai = np.concatenate([self._ai, np.frombuffer(pcm16, np.int16).astype(np.float32) / 32768.0])

    def interrupt(self) -> None:
        self._ai = np.zeros(0, np.float32)

    def candidate(self, pcm16: bytes) -> None:
        mic = self._up.resample_chunk(np.frombuffer(pcm16, np.int16).astype(np.float32) / 32768.0)
        # a stalled microphone (network, suspended tab) becomes silence, so both channels keep their place in time
        behind = int((time.monotonic() - self._t0) * RATE) - self.frames - mic.size
        while behind > RATE:                       # in pieces: somebody may have been silent for an hour
            piece = min(behind, 10 * RATE)
            self._write(np.zeros(piece, np.float32))
            behind -= piece
        self._write(mic)

    def _write(self, mic: np.ndarray) -> None:
        n = mic.size
        if not n:
            return
        ai, self._ai = self._ai[:n], self._ai[n:]
        self._out.write(np.stack([mic, np.pad(ai, (0, n - ai.size))], axis=1))
        self.frames += n

    def close(self) -> dict:
        """Finish the file. Returns its path, duration, size and digest; the caller stores and deletes it."""
        self._out.close()
        with open(self.path, 'rb') as f:
            digest = hashlib.file_digest(f, 'sha256').hexdigest()
        return {'path': self.path, 'duration_ms': self.frames * 1000 // RATE, 'size': os.path.getsize(self.path), 'sha256': digest}
