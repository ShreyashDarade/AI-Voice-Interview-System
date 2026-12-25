"""
A phone beside the candidate, filming the desk. It runs on whichever replica the phone reaches, independent of the
interview socket: it analyses its own pictures for phones and other people, and records that it is alive.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field

from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings

from . import services
from . import session_runtime as rt
from .consumers import CLOSE_BAD_TOKEN, CLOSE_ENDED, CLOSE_FULL, CLOSE_REPLACED, CLOSE_UNKNOWN, SUBPROTOCOL, TAG_CAMERA, db, extract_token
from .framework import session_tokens
from .framework.detector_helpers import SlidingHits
from .framework.signal_types import Category, Frame, Severity, Signal, Source
from .vision.image_decoding import BadFrame, decode_jpeg, frame_stats, thumbnail

logger = logging.getLogger(__name__)
ALIVE_EVERY_S = 5
MIN_GAP_S = 1.0                      # the phone page sends a picture every 1.5 s
SAME_PICTURES = 32                   # a real camera never delivers the same picture twice; a replayed one does
KEEP_S, KEEP_MAX = 3600.0, 1000      # what is remembered of a phone: for how long after its last connection, and of how many
# one thread of its own: phones must not take the threads that look at the candidates
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='side')


@dataclass
class _Phone:
    """What is known of one session's phone. It outlives the socket: connecting again must not start afresh."""
    used: float = 0.0
    alive: float = 0.0
    looked: float = 0.0
    job: Future | None = None                        # the picture being analysed (stays busy when its socket goes away)
    seen: deque = field(default_factory=lambda: deque(maxlen=SAME_PICTURES))
    # the phone sees the candidate from the side: one person is expected, and the phone itself is not in the picture
    phones: SlidingHits = field(default_factory=lambda: SlidingHits(5, 3))
    people: SlidingHits = field(default_factory=lambda: SlidingHits(6, 4))


class SideCameraConsumer(AsyncWebsocketConsumer):
    session_id = None
    _task = None
    open: dict[str, 'SideCameraConsumer'] = {}        # one phone per session in this process
    memory: dict[str, _Phone] = {}

    @classmethod
    def remember(cls, sid: str, now: float) -> _Phone:
        phone = cls.memory.pop(sid, None) or _Phone()
        for key in sorted((k for k in cls.memory if k not in cls.open), key=lambda k: cls.memory[k].used):      # longest idle first
            if now - cls.memory[key].used < KEEP_S and len(cls.memory) < KEEP_MAX:
                break
            del cls.memory[key]
        cls.memory[sid], phone.used = phone, now
        return phone

    async def connect(self):
        await self.accept(subprotocol=SUBPROTOCOL if SUBPROTOCOL in (self.scope.get('subprotocols') or []) else None)
        try:
            sid = session_tokens.verify(settings.PROCTOR['TOKEN_SECRET'], extract_token(self.scope), 'side_camera')['sub']
        except session_tokens.TokenError:
            return await self.close(code=CLOSE_BAD_TOKEN)
        if sid != str(self.scope['url_route']['kwargs']['session_id']):
            return await self.close(code=CLOSE_UNKNOWN)
        if not await db(services.side_camera_wanted)(sid):
            return await self.close(code=CLOSE_ENDED)
        if sid not in self.open and len(self.open) >= settings.MAX_CONCURRENT_INTERVIEWS:
            return await self.close(code=CLOSE_FULL)
        if (earlier := self.open.get(sid)) is not None:
            await earlier.close(code=CLOSE_REPLACED)
        self.open[sid] = self
        self.session_id, self._phone = sid, self.remember(sid, time.time())

    async def disconnect(self, code):
        if self.session_id and self.open.get(self.session_id) is self:
            del self.open[self.session_id]
        if self._task:
            self._task.cancel()

    async def receive(self, text_data=None, bytes_data=None):
        if self.session_id is None or not bytes_data or bytes_data[0] != TAG_CAMERA or len(bytes_data) > settings.PROCTOR['MAX_FRAME_BYTES']:
            return
        # one picture at a time, never a queue, and not more often than the page sends them
        phone, now = self._phone, time.time()
        if (phone.job is None or phone.job.done()) and now - phone.looked >= MIN_GAP_S:
            phone.looked = phone.used = now
            jpeg = bytes_data[13:]
            phone.job = _pool.submit(self._look, jpeg, now)
            self._task = asyncio.create_task(self._analyse(jpeg, phone.job, now))

    async def _analyse(self, jpeg: bytes, job: Future, now: float):
        phone = self._phone
        try:
            objects, thumb = await asyncio.wrap_future(job)
        except BadFrame:
            return
        except Exception:                          # noqa: BLE001
            logger.exception('second camera: picture could not be analysed')
            return
        live = thumb is not None and thumb not in phone.seen
        if live:                                   # covered pictures must not push real ones out of the history
            phone.seen.append(thumb)
        # only a picture that shows something, and that is not a repetition, counts as a working camera
        if live and now - phone.alive >= ALIVE_EVERY_S:
            phone.alive = now
            if not await db(services.side_camera_seen)(self.session_id):
                return await self.close(code=1000)
        phones = [o for o in objects if o.label == 'cell phone' and o.score >= 0.45]
        people = [o for o in objects if o.label == 'person' and o.score >= 0.6 and o.area >= 0.04]
        signals = []
        if phone.phones.push(bool(phones)) and phones:
            signals.append(self._signal('phone_detected', Category.ENVIRONMENT, Severity.HIGH, max(o.score for o in phones), now))
        if phone.people.push(len(people) > 1) and len(people) > 1:
            signals.append(self._signal('additional_person', Category.PRESENCE, Severity.MEDIUM, 0.65, now))
        if signals:
            await db(services.apply_signals)(self.session_id, signals, side=jpeg, now=now)

    @staticmethod
    def _look(jpeg: bytes, now: float):
        image = decode_jpeg(jpeg)
        extractor = rt.get_extractor()
        found = extractor.extract(Frame(image=image, ts=now, hints={'want_objects': True}))['objects'] if extractor else []
        look = frame_stats(image)
        covered = look['brightness'] < 15 or look['contrast'] < 6
        return found, None if covered else hashlib.sha256(thumbnail(image, 64).tobytes()).digest()

    @staticmethod
    def _signal(kind, category, severity, confidence, ts):
        return Signal(kind=kind, category=category, severity=severity, confidence=confidence, source=Source.VISION, ts=ts,
                      details={'camera': 'side'}, capture_evidence=True)
