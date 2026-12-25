"""
In-process runtime for a live session: the detector pipeline (temporal state) plus the shared vision extractor.

Only *temporal* detector state lives here. Anything that decides a verdict is persisted via services.apply_signals,
so losing a runtime (restart, other worker) never loses evidence; it only costs a few seconds of detector warm-up.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from django.conf import settings

from . import detectors  # noqa: F401  (registers every detector)
from .framework.detector_base import Event
from .framework.pipeline import FrameResult, Pipeline
from .framework.signal_types import Frame, Signal
from .models import ProctorSession
from .services import policy_for
from .vision.image_decoding import BadFrame, decode_jpeg, check_size

logger = logging.getLogger(__name__)

_extractor = None
_extractor_lock = threading.Lock()
_retry_at = 0.0


def get_extractor():
    """Process-wide VisionExtractor, or None while the models are unavailable (retried every 30 s)."""
    global _extractor, _retry_at
    if _extractor is not None or time.monotonic() < _retry_at:
        return _extractor
    with _extractor_lock:
        if _extractor is None and time.monotonic() >= _retry_at:
            cfg = settings.PROCTOR
            try:
                from .vision.feature_extractor import VisionExtractor
                ex = VisionExtractor(cfg['MODEL_DIR'], pool_size=cfg['POOL_SIZE'],
                                     use_objects=cfg['ENABLE_OBJECTS'], use_embedding=cfg['ENABLE_IDENTITY'],
                                     use_liveness=cfg['ENABLE_LIVENESS'])
                if not ex.capabilities()['faces']:
                    raise FileNotFoundError('face_landmarker model missing - run `manage.py fetch_models`')
                _extractor = ex
            except Exception as exc:      # noqa: BLE001
                _retry_at = time.monotonic() + 30
                logger.error('Vision disabled: %s', exc)
    return _extractor


def warm_up() -> None:
    """Load every pooled model and run it once. The first inference costs seconds, which must not hit a candidate."""
    ex = get_extractor()
    if ex is not None:
        ex.warm_up()
        logger.info('vision models ready')


def is_warm() -> bool:
    return _extractor is not None and _extractor.warm


def capabilities() -> dict:
    ex = get_extractor()
    return {'video': ex is not None, **(ex.capabilities() if ex else {'faces': False, 'objects': False, 'identity': False, 'liveness': False})}


SEEN_STEP_S = 2


@dataclass
class SessionRuntime:
    """Frames run in worker threads while events come from the socket task, so the pipeline is guarded by a lock."""
    session_id: str
    pipeline: Pipeline
    analyzed: int = 0                        # since the last save
    dropped: int = 0
    seen_s: int = 0                          # time in which at least one frame was analysed, counted in steps of SEEN_STEP_S
    _step: int = field(default_factory=lambda: int(time.time() // SEEN_STEP_S))     # this step may have been counted by the runtime before
    last_jpeg: bytes | None = None
    last_screen: bytes | None = None
    users: int = 0
    last_save: float = field(default_factory=time.time)
    _frame_times: list = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def handle_frame(self, jpeg: bytes, *, seq: int = 0, client_ts: float | None = None, arrival: float) -> FrameResult:
        try:
            img = decode_jpeg(jpeg)
        except BadFrame as exc:
            return FrameResult(error=f'bad_frame:{exc}')
        frame = Frame(image=img, ts=arrival, seq=seq, client_ts=client_ts, jpeg_size=len(jpeg))
        with self._lock:
            # the camera is delivering even if our own analysis then fails; that must not count against the candidate
            for d in self.pipeline.event_detectors:
                d.on_activity(arrival, 'frame', 'client')
            result = self.pipeline.process_frame(frame)
            if result.error is None:
                self.analyzed += 1
                if (step := int(arrival // SEEN_STEP_S)) != self._step:
                    self._step, self.seen_s = step, self.seen_s + SEEN_STEP_S
                self.last_jpeg = jpeg
        return result

    def handle_screen(self, jpeg: bytes) -> None:
        """Keep only the latest screen still, in memory. It is stored if a violation asks for evidence."""
        try:
            check_size(jpeg)
        except BadFrame:
            return
        self.last_screen = jpeg
        if (share := self.pipeline.detector('screen_share')) is not None:
            share.picture()                       # no lock: this is called on the event loop, which must not wait for a frame

    def set_reference(self, embedding) -> None:
        """The face this interview has to show, when it becomes known after the runtime was built (ID check)."""
        with self._lock:
            self.pipeline.set_reference(embedding)

    def handle_event(self, kind: str, data: dict, *, origin: str = 'client', ts: float | None = None) -> list[Signal]:
        with self._lock:
            return self.pipeline.process_event(Event(kind=kind, ts=ts if ts is not None else time.time(), data=data, origin=origin))

    def tick(self, now: float) -> list[Signal]:
        with self._lock:
            return self.pipeline.tick(now)

    def take_state(self) -> tuple[dict, int, int, int]:
        """State to persist, and what was counted since the previous call: frames analysed, frames dropped, seconds seen."""
        with self._lock:
            state, counted = self.pipeline.export_state(), (self.analyzed, self.dropped, self.seen_s)
            self.analyzed = self.dropped = self.seen_s = 0
            self.last_save = time.time()
        return state, *counted

    def allow_frame(self, now: float, max_hz: float) -> bool:
        self._frame_times = [t for t in self._frame_times if now - t < 2.0]
        if len(self._frame_times) >= max_hz * 2.0:
            return False
        self._frame_times.append(now)
        return True


def build_runtime(s: ProctorSession) -> SessionRuntime:
    state: dict[str, Any] = {'baseline': s.baseline, 'detectors': s.detector_state}
    pipe = Pipeline(policy_for(s), get_extractor(), state=state)
    if s.reference_embedding:
        pipe.set_reference(s.reference_embedding)
    return SessionRuntime(session_id=str(s.id), pipeline=pipe)
