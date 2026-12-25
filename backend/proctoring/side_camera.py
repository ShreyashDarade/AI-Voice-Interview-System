"""
A phone beside the candidate, filming the desk. It runs on whichever replica the phone reaches, independent of the
interview socket: it analyses its own pictures for phones and other people, and records that it is alive.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque

from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings

from . import services
from . import session_runtime as rt
from .consumers import CLOSE_BAD_TOKEN, CLOSE_ENDED, CLOSE_FULL, CLOSE_REPLACED, CLOSE_UNKNOWN, SUBPROTOCOL, TAG_CAMERA, db, extract_token, vision_pool
from .framework import session_tokens
from .framework.detector_helpers import SlidingHits
from .framework.signal_types import Category, Frame, Severity, Signal, Source
from .vision.image_decoding import BadFrame, decode_jpeg, frame_stats, thumbnail

logger = logging.getLogger(__name__)
ALIVE_EVERY_S = 5
MIN_GAP_S = 1.0                      # the phone page sends a picture every 1.5 s
SAME_PICTURES = 8                    # a real camera never delivers the same picture twice; a replayed one does


class SideCameraConsumer(AsyncWebsocketConsumer):
    session_id = None
    _task = None
    open: dict[str, 'SideCameraConsumer'] = {}        # one phone per session in this process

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
        self.session_id, self._alive, self._looked = sid, 0.0, 0.0
        self._seen: deque[bytes] = deque(maxlen=SAME_PICTURES)
        # the phone sees the candidate from the side: one person is expected, and the phone itself is not in the picture
        self._phones, self._people = SlidingHits(5, 3), SlidingHits(6, 4)

    async def disconnect(self, code):
        if self.session_id and self.open.get(self.session_id) is self:
            del self.open[self.session_id]
        if self._task:
            self._task.cancel()

    async def receive(self, text_data=None, bytes_data=None):
        if self.session_id is None or not bytes_data or bytes_data[0] != TAG_CAMERA or len(bytes_data) > settings.PROCTOR['MAX_FRAME_BYTES']:
            return
        # one picture at a time, never a queue, and not more often than the page sends them
        if (self._task is None or self._task.done()) and time.time() - self._looked >= MIN_GAP_S:
            self._looked = time.time()
            self._task = asyncio.create_task(self._analyse(bytes_data[13:]))

    async def _analyse(self, jpeg: bytes):
        now = time.time()
        try:
            objects, thumb = await asyncio.get_running_loop().run_in_executor(vision_pool(), self._look, jpeg, now)
        except BadFrame:
            return
        except Exception:                          # noqa: BLE001
            logger.exception('second camera: picture could not be analysed')
            return
        live = thumb is not None and thumb not in self._seen
        self._seen.append(thumb)
        # only a picture that shows something, and that is not a repetition, counts as a working camera
        if live and now - self._alive >= ALIVE_EVERY_S:
            self._alive = now
            if not await db(services.side_camera_seen)(self.session_id):
                return await self.close(code=1000)
        phones = [o for o in objects if o.label == 'cell phone' and o.score >= 0.45]
        people = [o for o in objects if o.label == 'person' and o.score >= 0.6 and o.area >= 0.04]
        signals = []
        if self._phones.push(bool(phones)) and phones:
            signals.append(self._signal('phone_detected', Category.ENVIRONMENT, Severity.HIGH, max(o.score for o in phones), now))
        if self._people.push(len(people) > 1) and len(people) > 1:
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
        return found, None if covered else thumbnail(image, 64).tobytes()

    @staticmethod
    def _signal(kind, category, severity, confidence, ts):
        return Signal(kind=kind, category=category, severity=severity, confidence=confidence, source=Source.VISION, ts=ts,
                      details={'camera': 'side'}, capture_evidence=True)
