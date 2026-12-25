"""
Records both sides of the conversation as the candidate heard it (Ogg Opus, candidate left, interviewer right).

The microphone arrives in real time and is the clock. The model produces speech faster than real time, so its audio
waits in a buffer that drains at playback speed and is cut when the candidate interrupts.

Encoding takes a noticeable part of a processor, so each recorder writes in a thread of its own and the conversation never waits for it.
"""
from __future__ import annotations

import hashlib
import logging
import os
import queue
import tempfile
import threading
import time

import numpy as np
import soundfile as sf
import soxr

RATE = 24_000
MIC_RATE = 16_000
MAX_AHEAD_S = 180
logger = logging.getLogger(__name__)


class Recorder:
    def __init__(self):
        fd, self.path = tempfile.mkstemp(prefix='interview-', suffix='.ogg')
        os.close(fd)
        self._out = sf.SoundFile(self.path, 'w', samplerate=RATE, channels=2, format='OGG', subtype='OPUS')
        self._up = soxr.ResampleStream(MIC_RATE, RATE, 1, dtype='float32')
        self._ai = np.zeros(0, np.float32)
        self._t0 = time.monotonic()
        self.frames = 0
        self._todo: queue.SimpleQueue = queue.SimpleQueue()
        self._thread = threading.Thread(target=self._run, name='recorder', daemon=True)
        self._thread.start()

    # -- called by the conversation; none of these waits ----------------------------------
    def interviewer(self, pcm16: bytes) -> None:
        self._todo.put((self._add_interviewer, pcm16))

    def interrupt(self) -> None:
        self._todo.put((self._cut,))

    def candidate(self, pcm16: bytes) -> None:
        self._todo.put((self._add_candidate, pcm16, time.monotonic()))

    def tick(self) -> None:
        """Every few seconds, so that a microphone that says nothing for an hour is not made up for all at once."""
        self._todo.put((self._fill, 0, time.monotonic()))

    # -- in the recorder's own thread --------------------------------------------------------
    def _run(self) -> None:
        while (job := self._todo.get()) is not None:
            try:
                job[0](*job[1:])
            except Exception:                      # noqa: BLE001 - one bad piece is not the end of the recording
                logger.exception('a piece of a recording was lost')

    def _add_interviewer(self, pcm16: bytes) -> None:
        if self._ai.size <= MAX_AHEAD_S * RATE:    # nobody listens to minutes of speech in advance; without a microphone it would only grow
            self._ai = np.concatenate([self._ai, np.frombuffer(pcm16, np.int16).astype(np.float32) / 32768.0])

    def _cut(self) -> None:
        self._ai = np.zeros(0, np.float32)

    def _add_candidate(self, pcm16: bytes, at: float) -> None:
        mic = self._up.resample_chunk(np.frombuffer(pcm16, np.int16).astype(np.float32) / 32768.0)
        self._fill(mic.size, at)
        self._write(mic)

    def _fill(self, coming: int, at: float) -> None:
        """A stalled microphone (network, suspended tab) becomes silence, so both channels keep their place in time."""
        behind = int((at - self._t0) * RATE) - self.frames - coming
        while behind > RATE:
            piece = min(behind, 10 * RATE)
            self._write(np.zeros(piece, np.float32))
            behind -= piece

    def _write(self, mic: np.ndarray) -> None:
        n = mic.size
        if not n:
            return
        ai, self._ai = self._ai[:n], self._ai[n:]
        self._out.write(np.stack([mic, np.pad(ai, (0, n - ai.size))], axis=1))
        self.frames += n

    def close(self) -> dict:
        """Finish the file. Returns its path, duration, size and digest; the caller stores and deletes it. Waits for the encoder: not on the event loop."""
        self._todo.put(None)
        self._thread.join()
        self._out.close()
        with open(self.path, 'rb') as f:
            digest = hashlib.file_digest(f, 'sha256').hexdigest()
        return {'path': self.path, 'duration_ms': self.frames * 1000 // RATE, 'size': os.path.getsize(self.path), 'sha256': digest}
