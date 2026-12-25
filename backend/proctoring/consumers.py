"""
Candidate WebSocket transport.

``ProctorMixin`` implements everything session-related (auth, frames, signed telemetry, back-pressure, escalation,
ownership) so the camera-check socket and the voice-interview socket behave identically.

Wire protocol (v2)
------------------
client -> server
  binary : 1-byte tag, then
             0x01  PCM16 mono 16 kHz microphone audio           (voice socket only)
             0x02  ``!Id`` (uint32 seq, float64 client time) + JPEG   webcam frame
             0x03  JPEG                                          screen still
  text   : {"type":"events","seq":int,"sig":str,"payload":str}   payload = JSON array of {"kind","ts","data"};
           sig = HMAC-SHA256(telemetry_key, "<session>:<seq>:" + payload)
           {"type":"heartbeat"} | {"type":"complete"}
server -> client
  {"type":"ready"|"status"|"notice"|"terminated"|"completed"|"error", ...}
Auth: ``Sec-WebSocket-Protocol: proctor.v2, <candidate_token>``.

The socket is accepted before it is refused, because browsers hide the close code of a rejected handshake.
"""
from __future__ import annotations

import asyncio
import json
import logging
import struct
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial

from autobahn.exception import Disconnected
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings

from api import metrics
from api.client_ip import scope_ip

from . import session_push, services
from . import session_runtime as rt
from .framework import session_tokens
from .framework.live_warnings import warning_for
from .framework.signal_types import Action, Category, Severity, Signal, Source
from .models import ProctorSession

logger = logging.getLogger(__name__)

SUBPROTOCOL = 'proctor.v2'
TAG_AUDIO, TAG_CAMERA, TAG_SCREEN = 1, 2, 3
CLOSE_BAD_TOKEN, CLOSE_TERMINATED, CLOSE_UNKNOWN, CLOSE_REPLACED, CLOSE_ENDED, CLOSE_NOT_STARTED, CLOSE_FULL = (
    4001, 4003, 4004, 4009, 4010, 4012, 4429)
ALLOWED_EVENT_KINDS = frozenset({'visibility', 'focus', 'fullscreen', 'clipboard', 'contextmenu', 'devtools',
                                 'displays', 'camera', 'shortcut', 'env', 'screen'})
MAX_BATCH_EVENTS = 50
MAX_PAYLOAD_BYTES = 32_768
MAX_EVENT_DATA_BYTES = 2_048
STATE_SAVE_INTERVAL_S = 15
TICK_INTERVAL_S = 4
MAX_BAD_MESSAGES = 50
CHECK_LIMIT_S = 30 * 60
CLOSE_SILENT = 4008
CLIENT_SHARE = 300                       # of the 500 places in the queue of events
HEARTBEAT_DB_INTERVAL_S = 8
SIDE_CAMERA_TIMEOUT_S = 15

#: Socket code runs DB work on the default executor. Channels' default sends it all through one thread per process.
db = partial(database_sync_to_async, thread_sensitive=False)

_vision_pool: ThreadPoolExecutor | None = None
RUNTIMES: dict[str, rt.SessionRuntime] = {}      # lets the camera-check socket hand its calibration to the next one


def vision_pool() -> ThreadPoolExecutor:
    global _vision_pool
    if _vision_pool is None:
        _vision_pool = ThreadPoolExecutor(max_workers=settings.PROCTOR['POOL_SIZE'], thread_name_prefix='vision')
    return _vision_pool


def extract_token(scope) -> str:
    offered = scope.get('subprotocols') or []
    return next((p for p in offered if p != SUBPROTOCOL), '') if SUBPROTOCOL in offered else ''


def clean_events(raw) -> list[dict]:
    """Validate a decoded events array. Unknown kinds and oversized data are dropped."""
    out = []
    for e in raw[:MAX_BATCH_EVENTS] if isinstance(raw, list) else []:
        if not isinstance(e, dict) or e.get('kind') not in ALLOWED_EVENT_KINDS:
            continue
        data = e.get('data') if isinstance(e.get('data'), dict) else {}
        if len(json.dumps(data, default=str)) <= MAX_EVENT_DATA_BYTES:
            out.append({'kind': e['kind'], 'data': {**data, 'client_ts': e.get('ts')}})
    return out


class ProctorMixin:
    session_id: str | None = None
    _noted: dict
    runtime: rt.SessionRuntime | None = None
    active_sockets = 0                       # of this process, all kinds of interview sockets
    by_tenant: Counter = Counter()
    _left = False
    _bad = 0
    _alive_at = _screen_at = 0.0
    _frame_task = None
    _tasks: tuple = ()

    # -- lifecycle ----------------------------------------------------------------
    async def __call__(self, scope, receive, send):
        """Whatever ends this consumer, its place is given back. Channels does not call ``disconnect`` after an exception."""
        try:
            await super().__call__(scope, receive, send)
        finally:
            if not self._left:
                await self.disconnect(1011)

    async def receive(self, text_data=None, bytes_data=None):
        """Messages come from the candidate's side. A message nobody can handle is an answer, not the end of the process."""
        try:
            now = time.time()
            if self.session_id is not None and now - self._alive_at >= 5:
                # Whatever arrives shows that the page is there. If only its own "heartbeat" counted, leaving that one message out would
                # pause the checks while the interview went on.
                self._alive_at = now
                self.feed('__heartbeat__', {})             # as the server's own: a flood of other messages must not push it out
            await self.on_message(text_data, bytes_data)
        except Exception as exc:                   # noqa: BLE001
            self._bad += 1
            if self._bad <= 3:
                logger.warning('message refused (%s)', type(exc).__name__)
            if self._bad > MAX_BAD_MESSAGES:
                return await self.close(code=CLOSE_BAD_TOKEN)
            await self.send_json({'type': 'error', 'code': 'bad_message'})

    @classmethod
    def full_for(cls, tenant_id) -> bool:
        """No team may take every place: beyond half of them, one has to stay free for somebody else."""
        places = settings.MAX_CONCURRENT_INTERVIEWS
        free, mine = places - cls.active_sockets, cls.by_tenant[tenant_id]
        return free <= 0 or (places > 1 and mine >= (places + 1) // 2 and free <= max(1, places // 4))

    async def refuse(self, code: int) -> None:
        await self.close(code=code)

    async def proctor_connect(self) -> ProctorSession | None:
        """Accept, authenticate and take ownership of the session. Returns None after closing on failure."""
        await self.accept(subprotocol=SUBPROTOCOL if SUBPROTOCOL in (self.scope.get('subprotocols') or []) else None)
        try:
            sid = session_tokens.verify(settings.PROCTOR['TOKEN_SECRET'], extract_token(self.scope), 'candidate')['sub']
        except session_tokens.TokenError:
            return await self.refuse(CLOSE_BAD_TOKEN)
        s = await db(ProctorSession.objects.filter(pk=sid).first)()
        url = self.scope['url_route']['kwargs']
        if s is None or str(url.get('session_id') or url.get('interview_id')) not in (str(s.id), str(s.interview_id)):
            return await self.refuse(CLOSE_UNKNOWN)
        if self.full_for(s.tenant_id):
            metrics.SOCKETS_REFUSED.inc()
            await db(services.hold)(sid, turned_away=True)               # the page tries again by itself; the time is given back
            return await self.refuse(CLOSE_FULL)
        self.conn_id = str(uuid.uuid4())
        self._ip = scope_ip(self.scope)
        self._ua = next((v.decode('latin-1') for k, v in self.scope.get('headers', []) if k == b'user-agent'), '')
        try:
            s, gap, issues = await db(services.attach_connection)(sid, self.conn_id, ip=self._ip, user_agent=self._ua)
        except services.ProctorError:
            return await self.refuse(CLOSE_ENDED)

        self.session_id, self._noted, self._tenant_id, self._opened = sid, {}, s.tenant_id, time.time()
        ProctorMixin.active_sockets += 1
        ProctorMixin.by_tenant[self._tenant_id] += 1
        metrics.SOCKETS.inc()
        await self._subscribe('group_add', sid)
        self.runtime = RUNTIMES.get(sid) or await db(rt.build_runtime)(s)
        RUNTIMES[sid] = self.runtime
        if s.reference_embedding:
            self.runtime.set_reference(s.reference_embedding)          # the document may have been shown after this runtime was made
        self.runtime.users += 1
        self._frame_task: asyncio.Task | None = None
        self._warned_size: asyncio.Task | None = None
        self._last_status = self._last_hb = 0.0
        self._done = False
        self._events: asyncio.Queue = asyncio.Queue(maxsize=500)
        self._tasks = [asyncio.create_task(self._event_worker()), asyncio.create_task(self._tick_loop())]
        if gap:
            self.feed('connection', {'state': 'reconnected', 'gap_s': gap})
        for issue in issues:
            self.feed('transport', issue)
        return s

    async def proctor_ready(self, s: ProctorSession, **extra) -> None:
        await self.send_json({'type': 'ready', **services.candidate_view(s), 'capabilities': rt.capabilities(),
                              'calibrated': self.runtime.pipeline.baseline.ready,
                              'next_telemetry_seq': s.telemetry_seq + 1, **extra})

    async def proctor_disconnect(self) -> None:
        if self.session_id is None:
            return
        sid, self.session_id = self.session_id, None
        ProctorMixin.active_sockets -= 1
        ProctorMixin.by_tenant[self._tenant_id] -= 1
        if ProctorMixin.by_tenant[self._tenant_id] <= 0:
            del ProctorMixin.by_tenant[self._tenant_id]
        metrics.SOCKETS.dec()
        for t in (*self._tasks, *([self._frame_task] if self._frame_task else [])):
            t.cancel()
        await self._subscribe('group_discard', sid)
        if self.runtime is not None:
            self.runtime.users -= 1
            if self.runtime.users <= 0:
                RUNTIMES.pop(sid, None)
            await db(services.save_runtime_state)(sid, *self.runtime.take_state())
        await db(services.connection_lost)(sid, self.conn_id)

    async def _subscribe(self, action: str, sid: str) -> None:
        try:
            await getattr(self.channel_layer, action)(session_push.group(sid), self.channel_name)
        except Exception:                      # noqa: BLE001 - without the push layer, polling still delivers every change
            logger.warning('push layer unreachable (%s)', action)

    async def send(self, *args, **kwargs) -> None:
        try:
            await super().send(*args, **kwargs)
        except Disconnected:
            pass                                   # the browser went away a moment ago; `disconnect` follows

    async def send_json(self, data: dict) -> None:
        await self.send(text_data=json.dumps(data, default=str))

    # -- state changes made elsewhere ------------------------------------------------
    async def session_changed(self, message: dict) -> None:
        """Channel-layer push (see ``session_push``)."""
        if message['event'] == 'replaced' and message.get('owner') != self.conn_id:
            await self._apply_status('replaced', None)
        elif message['event'] == 'ended':
            status = await db(services.poll)(self.session_id, self.conn_id)
            await self._apply_status('ended', status.session if status else None)

    async def _apply_status(self, status: str, s: ProctorSession | None) -> None:
        if self._done or status == 'ok':
            return
        self._done = True
        if status == 'replaced':
            await self.send_json({'type': 'error', 'code': 'replaced', 'message': 'This interview was opened somewhere else.'})
            await self.close(code=CLOSE_REPLACED)
        elif s is not None and s.state == ProctorSession.State.COMPLETED:
            await self.send_json({'type': 'completed'})
            await self.close(code=1000)
        else:
            await self.send_json({'type': 'terminated', 'message': 'This interview has ended.'})
            await self.close(code=CLOSE_TERMINATED)

    # -- inbound: frames ----------------------------------------------------------
    def proctor_binary(self, tag: int, data: bytes) -> None:
        """Never awaits, so camera analysis cannot delay microphone audio on the same socket."""
        cfg, now = settings.PROCTOR, time.time()
        if len(data) > cfg['MAX_FRAME_BYTES']:
            if not self._warned_size:
                self._warned_size = asyncio.create_task(self.send_json(
                    {'type': 'error', 'code': 'frame_too_large', 'max_bytes': cfg['MAX_FRAME_BYTES']}))
            return
        if tag == TAG_SCREEN:
            if now - self._screen_at >= 1.0:                 # the page sends one every 4 s
                self._screen_at = now
                self.runtime.handle_screen(data)
        elif tag == TAG_CAMERA and len(data) > 16:
            busy = self._frame_task is not None and not self._frame_task.done()
            if busy or not self.runtime.allow_frame(now, cfg['MAX_FRAME_RATE_HZ']):
                self.runtime.dropped += 1            # back-pressure: never queue, never fall behind real time
                metrics.FRAMES.labels('dropped').inc()
                return
            self._frame_task = asyncio.create_task(self._analyse(data, now))

    async def _analyse(self, data: bytes, now: float) -> None:
        try:
            seq, client_ts = struct.unpack('!Id', data[:12])
            with metrics.FRAME_SECONDS.time():
                result = await asyncio.get_running_loop().run_in_executor(
                    vision_pool(), partial(self.runtime.handle_frame, data[12:], seq=seq, client_ts=client_ts, arrival=now))
            metrics.FRAMES.labels('error' if result.error else 'analysed').inc()
            if result.error:
                logger.debug('frame skipped: %s', result.error)
                return
            await self._apply(result.signals, now)
            if not self._done and now - self._last_status >= 1.0:       # _apply may have ended the session
                self._last_status = now
                # a student sees live what the camera makes of them; a candidate only that their face is found
                shown = result.summary if self.runtime.pipeline.policy.name == 'practice' else {k: result.summary.get(k) for k in ('faces', 'calibrated')}
                await self.send_json({'type': 'status', **shown})
        except asyncio.CancelledError:
            raise
        except Exception:                      # noqa: BLE001
            logger.exception('frame handling failed')

    # -- inbound: events ----------------------------------------------------------
    def feed(self, kind: str, data: dict, origin: str = 'server', ts: float | None = None) -> None:
        """Queue one event for the pipeline. Order is kept; the queue is bounded."""
        if origin == 'client' and self._events.qsize() > CLIENT_SHARE:
            return                                 # room for what the server itself notices, however much the page sends
        try:
            self._events.put_nowait((kind, data, origin, ts if ts is not None else time.time()))
        except asyncio.QueueFull:
            logger.warning('event queue full; dropping %s', kind)

    async def _event_worker(self) -> None:
        while True:
            kind, data, origin, ts = await self._events.get()
            try:
                if kind == '__batch__':
                    await self._on_batch(data)
                elif kind == '__heartbeat__':
                    await self._on_heartbeat(ts)
                else:
                    signals = await asyncio.to_thread(self.runtime.handle_event, kind, data, origin=origin, ts=ts)
                    await self._apply(signals)
            except asyncio.CancelledError:
                raise
            except Exception:                  # noqa: BLE001
                logger.exception('event handling failed: %s', kind)

    async def proctor_text(self, data: dict) -> bool:
        """Returns True if the message was a proctoring message and has been handled."""
        t = data.get('type')
        if t == 'events':
            self.feed('__batch__', data, 'client')
        elif t == 'heartbeat':
            pass                                       # `receive` has counted it
        elif t == 'complete':
            await self.complete()
        else:
            return False
        return True

    async def complete(self, reason: str = 'candidate_completed') -> None:
        # counts must be stored first: the final verdict depends on how much video was analysed
        await db(services.save_runtime_state)(self.session_id, *self.runtime.take_state())
        try:
            s = await db(services.complete_session)(self.session_id, reason)
        except services.ProctorError as exc:            # during the camera check there is nothing to finish
            await self.send_json({'type': 'error', 'code': exc.code})
            return
        await self._apply_status('ended', s)

    async def _on_batch(self, data: dict) -> None:
        payload, seq, sig = data.get('payload'), data.get('seq'), data.get('sig')
        if not isinstance(payload, str) or not isinstance(seq, int) or len(payload) > MAX_PAYLOAD_BYTES:
            return
        key = session_tokens.derive_session_key(settings.PROCTOR['TOKEN_SECRET'], self.session_id)
        if not session_tokens.verify_batch(key, self.session_id, seq, payload, str(sig or '')):
            self.feed('transport', {'issue': 'bad_signature'})
            return
        ok, expected = await db(services.accept_telemetry_seq)(self.session_id, seq)
        if not ok:
            self.feed('transport', {'issue': 'seq_replay'})
            return
        if seq > expected:
            self.feed('transport', {'issue': 'seq_gap', 'missing': seq - expected})
        try:
            events = clean_events(json.loads(payload))
        except ValueError:
            return
        for e in events:
            self.feed(e['kind'], e['data'], 'client')

    async def _on_heartbeat(self, now: float) -> None:
        await asyncio.to_thread(self.runtime.handle_event, 'heartbeat', {}, origin='client', ts=now)
        if now - self._last_hb < min(HEARTBEAT_DB_INTERVAL_S, self.runtime.pipeline.policy.heartbeat_timeout_s / 4):
            return
        self._last_hb = now
        status = await db(services.heartbeat)(self.session_id, self.conn_id, ip=self._ip, user_agent=self._ua)
        await self._apply_status(status.status, status.session)
        for issue in status.issues:
            self.feed('transport', issue)

    # -- outbound ---------------------------------------------------------------
    async def _apply(self, signals, now: float | None = None) -> None:
        if not signals or self.session_id is None:
            return
        r = self.runtime
        res = await db(services.apply_signals)(self.session_id, signals, jpeg=r.last_jpeg, screen=r.last_screen, now=now)
        for ev in res.persisted:
            metrics.SIGNALS.labels(ev.kind).inc()
        d = res.decision
        if d is None:
            return
        if res.terminated:
            if not self._done:
                self._done = True
                await self.send_json({'type': 'terminated', 'message': d.message or 'This interview has ended.', 'strikes': d.strikes})
                await self.close(code=CLOSE_TERMINATED)
        else:
            await self._warn(res)

    async def _warn(self, res) -> None:
        """Tell the candidate at once what was noted, every time it counts, not only when the overall level rises."""
        policy, d = self.runtime.pipeline.policy, res.decision
        final = d.new_action and d.action >= Action.FLAG and policy.strikes_terminate and d.strikes >= policy.max_strikes - 1
        for ev in res.persisted:
            self._noted[ev.kind] = times = self._noted.get(ev.kind, 0) + 1
            if text := warning_for(ev.kind, times):
                await self.send_json({'type': 'notice', 'kind': ev.kind, 'level': 'flag' if final else 'warn', 'message': f'Last warning. {text}' if final else text,
                                      'times': times, 'pictured': bool(ev.evidence_sha256), 'strikes': d.strikes, 'max_strikes': policy.max_strikes})

    async def _tick_loop(self) -> None:
        while True:
            await asyncio.sleep(TICK_INTERVAL_S)
            try:
                now = time.time()
                status = await db(services.poll)(self.session_id, self.conn_id)
                if status is None or status.status != 'ok':
                    await self._apply_status(status.status if status else 'ended', status.session if status else None)
                    return
                if status.session.started_at is None and now - self._opened > CHECK_LIMIT_S:
                    return await self.close(code=CLOSE_NOT_STARTED)            # the camera check is not a place to stay
                if status.session.state == ProctorSession.State.PAUSED and now - self._alive_at > TICK_INTERVAL_S * 3:
                    return await self.close(code=CLOSE_SILENT)                 # a page that says nothing connects again when it is back
                # Also while it is paused: somebody who keeps the page from reporting itself is still being interviewed.
                if status.session.state in (ProctorSession.State.ACTIVE, ProctorSession.State.PAUSED):
                    await self._apply(await asyncio.to_thread(self.runtime.tick, now))
                await self._check_side_camera(status.session, now)
                await self.on_tick(status.session, now)
                if now - self.runtime.last_save >= STATE_SAVE_INTERVAL_S:
                    await db(services.save_runtime_state)(self.session_id, *self.runtime.take_state())
            except asyncio.CancelledError:
                raise
            except Exception:                  # noqa: BLE001
                logger.exception('tick failed')

    async def _check_side_camera(self, s: ProctorSession, now: float) -> None:
        if not self.runtime.pipeline.policy.require_side_camera:
            return
        on = s.side_camera_at is not None and now - s.side_camera_at.timestamp() < SIDE_CAMERA_TIMEOUT_S
        await self.send_json({'type': 'side_camera', 'on': on})
        if not on and s.state in (ProctorSession.State.ACTIVE, ProctorSession.State.PAUSED):
            await self._apply([Signal(kind='side_camera_missing', category=Category.DEVICE, source=Source.SYSTEM, confidence=0.9,
                                      severity=Severity.MEDIUM, ts=now)])

    async def on_tick(self, s: ProctorSession, now: float) -> None:
        """Hook for the voice socket."""


class ProctorConsumer(ProctorMixin, AsyncWebsocketConsumer):
    """Camera check before the interview, or proctoring for an interview held elsewhere (frames + telemetry, no voice)."""

    async def connect(self):
        s = await self.proctor_connect()
        if s is not None:
            await self.proctor_ready(s)

    async def disconnect(self, code):
        self._left = True
        await self.proctor_disconnect()

    async def on_message(self, text_data, bytes_data):
        if self.session_id is None:
            return
        if bytes_data:
            self.proctor_binary(bytes_data[0], bytes_data[1:])
        elif text_data and len(text_data) <= settings.PROCTOR['MAX_WS_MESSAGE_BYTES']:
            try:
                handled = await self.proctor_text(json.loads(text_data))
            except (json.JSONDecodeError, AttributeError):
                handled = False
            if not handled:
                await self.send_json({'type': 'error', 'code': 'bad_message'})
