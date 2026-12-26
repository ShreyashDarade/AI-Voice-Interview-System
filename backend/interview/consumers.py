"""
Voice-interview WebSocket: ``ProctorMixin`` plus the voice bridge, transcript, recording and time limits.

Server -> client, in addition to the proctoring messages:
  binary : 24 kHz PCM16 interviewer audio
  text   : {"type":"interrupted"}                       stop playing queued audio
           {"type":"transcript","speaker","text","final"}   text is the whole turn so far
           {"type":"speech","on":bool}                    the candidate started or stopped speaking
           {"type":"exercise","question","prompt","function","starter","tests"}   open the editor
           {"type":"voice","status":"connected"|"reconnecting"|"unavailable"}
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import time
from collections import Counter, OrderedDict
from datetime import timedelta

from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings
from django.core.files import File
from django.db import transaction
from django.db.models import F, Max
from django.utils import timezone

from accounts import usage_services
from api import metrics
from core.models import CodeSubmission, Interview, Recording, TranscriptTurn
from llm import LLMUnavailable
from llm.model_factory import ModelFactory
from proctoring import services as proctor_services
from proctoring.consumers import CLOSE_NOT_STARTED, TAG_AUDIO, ProctorMixin, db
from proctoring.models import ProctorSession

from . import interviewer_prompts
from .audio_recorder import Recorder
from .speaker_check import SpeakerCheck
from .speech_detector import SpeechDetector
from .voice_bridge import END_TOOL, EXERCISE_TOOL, OUTPUT_RATE, VoiceBridge, VoiceEvents, VoiceKeyRefused, VoiceUnavailable, build_bridge

logger = logging.getLogger(__name__)

MAX_CODE_CHARS, MAX_CODE_RUNS, MAX_SUBMISSIONS = 20_000, 200, 5
SILENCE_S, MAX_CHECK_INS = 30, 2      # ask a silent candidate whether they need time; at most twice in a row
OPENING_LIMIT_S = 60                 # after this long the candidate is heard, whether the interviewer has finished its opening or not
PLAYER_RESERVE_S = 0.28              # the page collects this much before the first word (public/speaker-worklet.js)
SOUND_BURST_S = 6.0                  # a slow connection delivers late sound at once
MAX_RETURNS = 60
MAX_AUDIO_BYTES = 64_000             # 2 s of PCM16 at 16 kHz
CLOSE_VOICE_UNAVAILABLE = 4002


_speakers: OrderedDict[str, tuple[float, SpeakerCheck]] = OrderedDict()
_sound: OrderedDict[str, list[float]] = OrderedDict()                # [seconds of sound a session may still send, since when], shared by its connections
_closing: set[asyncio.Task] = set()


def speaker_for(session: str) -> SpeakerCheck:
    """Coming back within a quarter of an hour goes on with the voice learned before, so reconnecting does not introduce somebody new.
    In memory only: a voice is never written down."""
    now = time.monotonic()
    for old in [k for k, (at, _) in list(_speakers.items()) if now - at > 900 and k != session] + list(_speakers)[:-200]:
        _speakers.pop(old, None)
    check = _speakers[session][1] if session in _speakers else SpeakerCheck()
    _speakers[session] = (now, check)
    _speakers.move_to_end(session)
    return check


class InterviewConsumer(ProctorMixin, AsyncWebsocketConsumer):
    interview: Interview | None = None
    _voice_task: asyncio.Task | None = None
    _bridge: VoiceBridge | None = None
    _recorder: Recorder | None = None
    _speaker_task: asyncio.Task | None = None
    _voice_since: float | None = None

    # -- lifecycle ----------------------------------------------------------------
    async def connect(self):
        s = await self.proctor_connect()
        if s is None:
            return
        if s.state != ProctorSession.State.ACTIVE:
            await self.close(code=CLOSE_NOT_STARTED)
            return
        self.interview = await db(Interview.objects.select_related('resume', 'tenant').get)(pk=s.interview_id)
        # A new connection opens a paid voice session, so the time limit and the number of returns are checked before, not only while it runs.
        # Every connection counts, also one that replaces another without a break.
        limit = timedelta(minutes=self.interview.duration_minutes + settings.INTERVIEW_HARD_LIMIT_EXTRA_MINUTES, seconds=s.held_s)
        opens = await db(self._count_open)()
        if opens > MAX_RETURNS or self.interview.start_time and timezone.now() - self.interview.start_time > limit:
            return await self.complete('time_limit' if opens <= MAX_RETURNS else 'too_many_reconnects')
        self._turn: dict | None = None
        self._wrapped_up = self._ending = False
        self._farewell = False                     # the goodbye is said; a model that goes on talking is not heard any more
        self._code_runs, self._code_finals = await db(self._code_so_far)()              # a reconnect does not start the count again
        self._coding = False                         # an exercise is open: silence is expected
        self._exercise_seen = False                  # opened, or the interviewer was reminded of it
        self._last_speech, self._check_ins = time.time(), 0
        self._sound = _sound.setdefault(str(s.id), [SOUND_BURST_S, time.monotonic()])         # a new connection brings no new allowance
        _sound.move_to_end(str(s.id))
        while len(_sound) > 500:
            _sound.popitem(last=False)
        self._voiced, self._words = 0.0, 0           # seconds of candidate speech, and words made of it, since the last question
        self._speech_ended: float | None = None
        self._play_until = 0.0
        # The first words of the interviewer cannot be interrupted. Until they have been heard the model gets silence: a noise, a "hello" or the
        # interviewer's own voice from the loudspeaker would count as an answer, and it would greet the candidate again.
        self._opening, self._opening_ends = True, time.time() + OPENING_LIMIT_S
        # When the current turn became audible. Transcripts arrive later, often only when the speaker has finished.
        self._began: dict[str, int | None] = {'candidate': None, 'interviewer': None}
        self._model_quiet = asyncio.Event()          # set between the interviewer's turns
        self._vad = await asyncio.to_thread(SpeechDetector)
        self._voice_chunks: asyncio.Queue[tuple[bytes, bool]] = asyncio.Queue(maxsize=300)
        self._speaker_task = asyncio.create_task(self._compare_voices(str(s.id)))
        if settings.RECORDING_ENABLED:
            self._recorder = Recorder()
            self._recording_offset = self._offset_ms()
        past = await db(self._past_turns)()
        self._opening = not past
        if past and str(s.id) not in _speakers:
            await db(proctor_services.note)(s.id, 'voice_reference_renewed', {'turns_before': len(past)})
        await self.proctor_ready(s, started_at=self.interview.start_time and self.interview.start_time + timedelta(seconds=s.held_s), duration_minutes=self.interview.duration_minutes,
                                 server_time=timezone.now(), turns=past)
        if (index := (self.interview.plan or {}).get('open_exercise')) in self._exercises():
            await self._show_exercise(index)                 # the page was reloaded in the middle of it
        try:
            plan = self.interview.plan or {}
            self._voices = await db(lambda: ModelFactory(self.interview.tenant).voices(plan.get('voice_model', ''), plan.get('voice_providers')))()
            self._bridge = self._open_bridge(handle=self.interview.voice_handle, resuming=bool(past))
        except (LLMUnavailable, VoiceUnavailable) as exc:
            logger.error('voice is not configured: %s', exc)
            await self.send_json({'type': 'voice', 'status': 'unavailable'})
            await self._wait_for_us()
            return
        self._voice_task = asyncio.create_task(self._run_voice())

    async def _count_voice(self) -> None:
        """Book the time the current voice model was in use on its key."""
        since, self._voice_since = self._voice_since, None
        if since is not None:
            # rounded up, and never nothing: opening a voice session costs as well
            await db(usage_services.record)(self.interview.tenant_id, self._voices[0].provider, 'voice', seconds=max(5, math.ceil(time.monotonic() - since)))

    def _open_bridge(self, *, handle: str, resuming: bool) -> VoiceBridge:
        choice, self._voice_since = self._voices[0], time.monotonic()
        return build_bridge(
                choice.provider, api_key=choice.api_key, model=choice.model, language=self.interview.language,
                system_prompt=interviewer_prompts.system_prompt(self.interview), handle=handle,
                resuming=resuming, recap=db(self._recap), tools=(END_TOOL, EXERCISE_TOOL) if self._exercises() else (END_TOOL,),
                events=VoiceEvents(audio=self._on_audio, interrupted=self._on_interrupted, transcript=self._on_transcript,
                                   turn_complete=self._on_turn_complete, handle=db(self._save_handle), status=self._on_status,
                                   tool=self._on_tool,
                                   unheard_ms=lambda: max(0, int((self._play_until - time.time()) * 1000))))

    async def disconnect(self, code):
        self._left = True
        for task in (self._speaker_task, self._voice_task):
            if task:
                task.cancel()
        # The server gives up on a closed connection after ten seconds; storing a long recording can take more. So it goes on by itself.
        task = asyncio.create_task(self._close_down())
        _closing.add(task)
        task.add_done_callback(_closing.discard)
        await asyncio.shield(task)

    async def _close_down(self):
        # the place of this interview first; then each step on its own, so that one that fails does not keep the others from running
        for step in (self._keep_last_turn, self.proctor_disconnect, self._count_voice, self._keep_recording):
            try:
                await step()
            except Exception:                      # noqa: BLE001
                logger.exception('%s failed while an interview socket closed', step.__name__)

    def _count_open(self) -> int:
        Interview.objects.filter(pk=self.interview.pk).update(voice_opens=F('voice_opens') + 1)
        return Interview.objects.values_list('voice_opens', flat=True).get(pk=self.interview.pk)

    async def _keep_last_turn(self):
        if self.interview is not None and hasattr(self, '_turn'):
            await self._flush_turn()

    async def _keep_recording(self):
        if self._recorder is not None:
            recorder, self._recorder = self._recorder, None
            await db(self._store_recording)(recorder)

    async def _run_voice(self):
        try:
            while True:
                try:
                    await self._bridge.run(interviewer_prompts.OPENING)
                except VoiceUnavailable as exc:
                    await self._count_voice()
                    if isinstance(exc, VoiceKeyRefused):
                        await db(usage_services.key_refused)(self.interview.tenant_id, self._voices[0].provider)
                    if len(self._voices) < 2:
                        raise
                    failed = self._voices.pop(0)
                    logger.warning('voice model %s:%s failed (%s), moving to %s:%s', failed.provider, failed.model, exc, self._voices[0].provider, self._voices[0].model)
                    await self._flush_turn()
                    await db(self._save_voice)(f'{self._voices[0].provider}:{self._voices[0].model}')
                    self._bridge = self._open_bridge(handle='', resuming=bool(await db(self._past_turns)()))
        except VoiceUnavailable:
            await self.send_json({'type': 'voice', 'status': 'unavailable'})
            await self._wait_for_us()
        except asyncio.CancelledError:
            raise
        except Exception:                          # noqa: BLE001
            logger.exception('voice bridge crashed')
            await self._wait_for_us()

    async def _wait_for_us(self):
        """No interviewer. That is not the candidate's fault: the session waits half an hour, and the time is given back."""
        if self.session_id is not None:
            await db(proctor_services.hold)(self.session_id)
            # nor does this connection count: trying again while the interviewer is away must not use up the returns
            await db(Interview.objects.filter(pk=self.interview.pk, voice_opens__gt=0).update)(voice_opens=F('voice_opens') - 1)
        await self.close(code=CLOSE_VOICE_UNAVAILABLE)

    # -- inbound ------------------------------------------------------------------
    async def on_message(self, text_data, bytes_data):
        if self.session_id is None or self._voice_task is None:
            return
        if bytes_data:
            if bytes_data[0] == TAG_AUDIO:
                await self._on_microphone(bytes_data[1:])
            else:
                self.proctor_binary(bytes_data[0], bytes_data[1:])
        elif text_data and len(text_data) <= settings.PROCTOR['MAX_WS_MESSAGE_BYTES']:
            try:
                message = json.loads(text_data)
                handled = await self._on_code(message) if message.get('type') == 'code' else await self.proctor_text(message)
            except (json.JSONDecodeError, AttributeError, TypeError, ValueError):
                handled = False
            if not handled:
                await self.send_json({'type': 'error', 'code': 'bad_message'})

    async def _on_microphone(self, pcm16: bytes):
        if not pcm16 or len(pcm16) > MAX_AUDIO_BYTES or len(pcm16) % 2:
            return
        # sound arrives as fast as it is spoken; more than that is not a microphone, and would run on the team's AI bill
        now = time.monotonic()
        self._sound[0] = min(SOUND_BURST_S, self._sound[0] + (now - self._sound[1]) * 1.1) - len(pcm16) / 32_000
        self._sound[1] = now
        if self._sound[0] < 0:
            self._sound[0] += len(pcm16) / 32_000
            return
        if self._recorder is not None:
            self._recorder.candidate(pcm16)
        if self._opening and time.time() >= self._opening_ends:
            await self._open_floor()
        await self._bridge.send_audio(bytes(len(pcm16)) if self._opening else pcm16)
        change = self._vad.feed(pcm16)
        if self._vad.speaking and time.time() >= self._play_until:
            self._voiced += len(pcm16) / 32_000
        if not self._voice_chunks.full():
            # not while the interviewer is audible: a loudspeaker would sound like a second person
            self._voice_chunks.put_nowait((pcm16, self._vad.speaking and time.time() >= self._play_until))
        if change is not None:
            self.feed('vad', {'speech': change})
            await self.send_json({'type': 'speech', 'on': change})
            self._last_speech, self._check_ins = time.time(), 0
            if change:
                self.feed('turn', {'phase': 'user_start'})
                if self._began['candidate'] is None:
                    self._began['candidate'] = max(0, self._offset_ms() - 400)      # detection lag
            else:
                self._speech_ended = time.monotonic()

    async def _open_floor(self):
        self._opening, self._voiced, self._words = False, 0.0, 0
        self._began['candidate'] = None
        await self.send_json({'type': 'floor'})

    async def _compare_voices(self, session: str):
        """Report a voice unlike the candidate's. In a task of its own, so that the model never delays the microphone."""
        try:
            check = await asyncio.to_thread(speaker_for, session)
        except FileNotFoundError as exc:
            logger.error('second-voice check is off: %s', exc)
            return
        while True:
            pcm16, speaking = await self._voice_chunks.get()
            try:
                _speakers[session] = (time.monotonic(), check)                 # in use, so not forgotten
                if found := await asyncio.to_thread(check.feed, pcm16, speaking):
                    self.feed('speaker', found)
            except Exception:                      # noqa: BLE001 - never let it end the interview
                logger.exception('second-voice check failed')

    # -- from the model -------------------------------------------------------------
    async def _on_audio(self, pcm16: bytes):
        if self._farewell:
            return
        self._model_quiet.clear()
        if self._speech_ended is not None:
            metrics.VOICE_FIRST_AUDIO.observe(time.monotonic() - self._speech_ended)
            self._speech_ended = None
        if self._recorder is not None:
            self._recorder.interviewer(pcm16)
        starts = max(time.time() + PLAYER_RESERVE_S, self._play_until)
        if self._began['interviewer'] is None:
            self._began['interviewer'] = self._offset_ms() + int((starts - time.time()) * 1000)
        self._play_until = starts + len(pcm16) / 2 / OUTPUT_RATE
        await self.send(bytes_data=pcm16)

    async def _on_interrupted(self):
        if self._recorder is not None:
            self._recorder.interrupt()
        self._play_until = time.time()
        await self.send_json({'type': 'interrupted'})
        await self._flush_turn()

    async def _on_transcript(self, speaker: str, text: str):
        if self._farewell and speaker == 'interviewer':
            return
        if self._turn is None or self._turn['speaker'] != speaker:
            await self._flush_turn()
            if not text.strip():
                return
            if speaker == 'interviewer':
                await self._judge_sound()
            began = self._began[speaker]
            self._turn = {'speaker': speaker, 'text': '', 'offset_ms': self._offset_ms() if began is None else began}
        self._turn['text'] += text
        await self.send_json({'type': 'transcript', 'speaker': speaker, 'text': self._turn['text'].strip(), 'final': False})

    async def _judge_sound(self):
        """Called when the interviewer starts to reply: was there an answer, or only sound?"""
        voiced, words, self._voiced, self._words = self._voiced, self._words, 0.0, 0
        if voiced >= 2.0 and words < voiced * 0.6 and not self._opening:
            logger.info('unclear reply: %.1f s of sound, %d words', voiced, words)
            await self.send_json({'type': 'unclear'})
            await self._bridge.say(interviewer_prompts.UNCLEAR.format(seconds=round(voiced)))

    async def _on_turn_complete(self):
        # some models answer the tool call that ends the interview with a second goodbye
        if self._ending and self._turn is not None and self._turn['speaker'] == 'interviewer':
            self._farewell = True
        await self._flush_turn()
        self._model_quiet.set()
        if self._opening and self._play_until:
            self._opening_ends = min(self._opening_ends, self._play_until + 0.3)
        # the candidate hears the end later than the model finishes sending it
        self.feed('turn', {'phase': 'ai_end'}, ts=max(time.time(), self._play_until))

    async def _on_status(self, status: str):
        await self.send_json({'type': 'voice', 'status': status})

    async def _on_tool(self, name: str, args: dict) -> tuple[str, bool]:
        logger.info('interviewer called %s %s', name, args)
        if name == END_TOOL:
            if not self._ending:
                self._ending = True
                self._goodbye = asyncio.create_task(self._finish_after_goodbye())
            return 'ok', False
        if name == EXERCISE_TOOL:
            number = str(args.get('question') or '')
            index = int(number) - 1 if number.isdecimal() and len(number) < 4 else -1
            exercise = self._exercises().get(index)
            if exercise is None:
                return f'There is no exercise with that number. Exercises: {[i + 1 for i in self._exercises()]}', True
            await db(self._note_exercise)(index)
            await self._show_exercise(index)
            return 'The exercise is on the screen. Stay silent and let the candidate work.', False
        return 'unknown tool', True

    # -- coding exercises -----------------------------------------------------------------
    def _exercises(self) -> dict[int, dict]:
        return {i: q['exercise'] for i, q in enumerate((self.interview.plan or {}).get('questions') or []) if q.get('exercise')}

    def _code_so_far(self) -> tuple[int, dict[int, int]]:
        rows = CodeSubmission.objects.filter(interview_id=self.interview.pk).values_list('question', 'final')
        return len(rows), Counter(q for q, final in rows if final)

    async def _show_exercise(self, index: int) -> None:
        self._coding = self._exercise_seen = True
        await self.send_json({'type': 'exercise', 'question': index, **self._exercises()[index]})

    def _note_exercise(self, index: int | None) -> None:
        """Which exercise is open, so that a reload shows it again."""
        with transaction.atomic():
            i = Interview.objects.select_for_update().only('id', 'plan').get(pk=self.interview.pk)
            i.plan = {**(i.plan or {}), 'open_exercise': index}
            i.save(update_fields=['plan'])

    async def _on_code(self, data: dict) -> bool:
        """``{"type":"code","question","language","code","results":{"passed","total","output"},"final"}``"""
        index, language, code = data.get('question'), data.get('language'), data.get('code')
        exercise = self._exercises().get(index) if isinstance(index, int) else None
        if exercise is None or language not in exercise['starter'] or not isinstance(code, str) or len(code) > MAX_CODE_CHARS:
            return False
        raw = data.get('results') if isinstance(data.get('results'), dict) else {}
        total = len(exercise['tests'])
        results = {'passed': max(0, min(total, int(raw.get('passed') or 0))), 'total': total, 'output': str(raw.get('output') or '')[:2000]}
        final = data.get('final') is True
        if self._code_runs >= MAX_CODE_RUNS or final and self._code_finals.get(index, 0) >= MAX_SUBMISSIONS:
            return True
        self._code_runs += 1
        if final:
            self._code_finals[index] = self._code_finals.get(index, 0) + 1
        code, results['output'] = code.replace('\x00', ''), results['output'].replace('\x00', '')        # PostgreSQL cannot store it
        await db(CodeSubmission.objects.create)(interview_id=self.interview.pk, question=index, language=language, code=code,
                                                results=results, final=final, offset_ms=self._offset_ms())
        if final:
            self._coding = False
            await db(self._note_exercise)(None)
        if final and not self._ending:
            await self._bridge.say(interviewer_prompts.code_submitted(index + 1, language, code, results), answer=True)
        return True

    async def _finish_after_goodbye(self):
        # the goodbye may still be generated after the tool call, and takes longer to play than to generate
        self._model_quiet.clear()
        try:
            await asyncio.wait_for(self._model_quiet.wait(), 12)
        except TimeoutError:
            pass
        until = time.time() + 60                   # a goodbye is short; whatever else is said now does not prolong the interview
        while (left := min(self._play_until, until) - time.time()) > 0:
            await asyncio.sleep(left)
        await asyncio.sleep(1.0)
        if self.session_id is not None:
            await self._flush_turn()
            await self.complete('interviewer_finished')

    async def on_tick(self, s: ProctorSession, now: float) -> None:
        if self.interview is None or not self.interview.start_time:
            return
        if self._recorder is not None:
            self._recorder.tick()
        minutes = (now - self.interview.start_time.timestamp() - s.held_s) / 60
        if minutes >= self.interview.duration_minutes + settings.INTERVIEW_HARD_LIMIT_EXTRA_MINUTES:
            self._ending = True
            await self._flush_turn()
            await self.complete('time_limit')
        elif self._ending:
            return
        elif not self._wrapped_up and minutes >= self.interview.duration_minutes - 1:
            self._wrapped_up = True
            await self._bridge.say(interviewer_prompts.WRAP_UP)
        elif not self._exercise_seen and self._exercises() and minutes >= self.interview.duration_minutes / 2:
            # small models lose track of the time; the exercise is part of what every candidate gets
            self._exercise_seen = True
            await self._bridge.say(interviewer_prompts.exercise_due(min(self._exercises()) + 1))
        elif (s.state == ProctorSession.State.ACTIVE and not self._coding and not self._vad.speaking and self._check_ins < MAX_CHECK_INS
              and now - max(self._last_speech, self._play_until) > SILENCE_S):
            self._check_ins += 1
            self._last_speech = now
            await self._bridge.say(interviewer_prompts.SILENCE, answer=True)

    # -- persistence ------------------------------------------------------------------
    def _offset_ms(self) -> int:
        return max(0, int((timezone.now() - self.interview.start_time).total_seconds() * 1000))

    async def _flush_turn(self):
        turn, self._turn = self._turn, None
        if turn:
            self._began[turn['speaker']] = None
        if turn and turn['speaker'] == 'candidate':
            text = turn['text']           # Japanese, Chinese and Thai are written without spaces
            self._words += len(text) // 2 if self.interview.language.split('-')[0] in ('ja', 'cmn', 'th') else len(text.split())
        if turn and turn['text'].strip():
            await db(self._store_turn)(turn)
            await self.send_final(turn)

    async def send_final(self, turn: dict):
        try:
            await self.send_json({'type': 'transcript', 'speaker': turn['speaker'], 'text': turn['text'].strip(), 'final': True})
        except Exception:                          # noqa: BLE001 - the socket may already be gone; the turn is stored
            pass

    @transaction.atomic
    def _store_turn(self, turn: dict):
        Interview.objects.select_for_update().only('id').get(pk=self.interview.pk)
        last = TranscriptTurn.objects.filter(interview_id=self.interview.pk).aggregate(m=Max('seq'))['m'] or 0
        TranscriptTurn.objects.create(interview_id=self.interview.pk, seq=last + 1, speaker=turn['speaker'],
                                      text=turn['text'].strip(), offset_ms=turn['offset_ms'])

    def _past_turns(self) -> list[dict]:
        return list(self.interview.turns.values('speaker', 'text'))

    def _recap(self) -> str:
        return interviewer_prompts.recap(self.interview.turns.all())

    def _save_voice(self, model: str):
        """The interview has moved to another model; a reconnect continues there."""
        with transaction.atomic():
            i = Interview.objects.select_for_update().only('id', 'plan').get(pk=self.interview.pk)
            i.plan = {**(i.plan or {}), 'voice_model': model}
            i.voice_handle = ''
            i.save(update_fields=['plan', 'voice_handle'])

    def _save_handle(self, handle: str):
        Interview.objects.filter(pk=self.interview.pk).update(voice_handle=handle)

    def _store_recording(self, recorder: Recorder):
        info = recorder.close()
        try:
            if info['duration_ms'] < 1000:
                return
            rec = Recording(interview_id=self.interview.pk, offset_ms=self._recording_offset, duration_ms=info['duration_ms'],
                            size=info['size'], sha256=info['sha256'],
                            expires_at=timezone.now() + timedelta(days=self.interview.tenant.evidence_retention_days or settings.PROCTOR['SESSION_RETENTION_DAYS']))
            with open(info['path'], 'rb') as f:
                rec.file.save(f"{self._recording_offset:09d}.ogg", File(f), save=False)
            rec.save()
        finally:
            os.unlink(info['path'])
