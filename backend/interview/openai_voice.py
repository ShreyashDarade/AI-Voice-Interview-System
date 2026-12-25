"""
OpenAI Realtime. Sessions cannot be resumed, so after a reconnect the model gets a recap of the transcript.

The candidate's words are transcribed by a separate model and arrive *after* the interviewer has begun to answer. The
interviewer's transcript is held back until then, so turns are stored in the order they were spoken.

A reply can begin with a remark of the model to itself ("let me think how to set this up"), as a message of its own before the real one.
It is held back: when a real message follows it is dropped, otherwise (a goodbye before a tool call) it is what the candidate should hear.
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import json

import numpy as np
import soxr
from openai import AsyncOpenAI

from .voice_bridge import OUTPUT_RATE, TOOLS, VoiceBridge

VOICE = 'marin'
TRANSCRIBER = 'gpt-4o-mini-transcribe'
WAIT_FOR_CANDIDATE_S = 4.0
_PCM = {'type': 'audio/pcm', 'rate': OUTPUT_RATE}


class OpenAIVoice(VoiceBridge):
    @contextlib.asynccontextmanager
    async def open(self):
        async with AsyncOpenAI(api_key=self.api_key) as client, client.realtime.connect(model=self.model) as session:
            await session.session.update(session={
                'type': 'realtime', 'instructions': self.system_prompt, 'output_modalities': ['audio'],
                'audio': {
                    'input': {'format': _PCM, 'noise_reduction': {'type': 'near_field'},
                              'transcription': {'model': TRANSCRIBER, 'language': self.language.split('-')[0].replace('cmn', 'zh')},
                              # waits longer when the sentence sounds unfinished
                              'turn_detection': {'type': 'semantic_vad', 'eagerness': 'low', 'interrupt_response': True}},
                    'output': {'format': _PCM, 'voice': VOICE}},
                'tools': [{'type': 'function', 'name': t, 'description': TOOLS[t][0], 'parameters': TOOLS[t][1]} for t in self.tools]})
            self._up = soxr.ResampleStream(16_000, OUTPUT_RATE, 1, dtype='int16')
            self._waiting: set[str] = set()              # candidate items whose words have not arrived
            self._held: list[tuple[str, str]] = []       # ("text"|"done", interviewer transcript fragment)
            self._release: asyncio.Task | None = None
            self._speaking = self._answer_next = False   # a response is being generated; another is due after it
            self._item, self._sent_ms = '', 0            # interviewer item now playing, and how much audio it has
            self._remark = ''                            # item that may be a remark of the model to itself
            self._remarks: list[tuple[str, bytes | str]] = []
            yield session

    async def push_audio(self, pcm16: bytes) -> None:
        out = self._up.resample_chunk(np.frombuffer(pcm16, np.int16))
        if out.size:
            await self.session.input_audio_buffer.append(audio=base64.b64encode(out.tobytes()).decode())

    async def push_note(self, text: str, *, answer: bool) -> None:
        await self.session.conversation.item.create(
            item={'type': 'message', 'role': 'system', 'content': [{'type': 'input_text', 'text': text}]})
        if answer:
            await self._answer()

    async def _answer(self) -> None:
        if self._speaking:                   # only one response at a time is allowed
            self._answer_next = True
        else:
            self._speaking = True
            await self.session.response.create()

    async def receive(self) -> None:
        async for e in self.session:
            match e.type:
                case 'response.output_item.added':
                    if e.item.type == 'message':
                        self._remarks.clear()
                        self._remark = e.item.id if getattr(e.item, 'phase', None) == 'commentary' else ''
                    else:
                        await self._say_remark()
                case 'response.output_audio.delta':
                    pcm = base64.b64decode(e.delta)
                    if e.item_id == self._remark:
                        self._remarks.append((e.item_id, pcm))
                    else:
                        await self._play(e.item_id, pcm)
                case 'response.output_audio_transcript.delta':
                    if e.item_id == self._remark:
                        self._remarks.append((e.item_id, e.delta))
                    else:
                        await self._interviewer('text', e.delta)
                case 'response.created':
                    self._speaking = True
                case 'response.done':
                    self._speaking = False
                    if e.response.status == 'completed':
                        await self._say_remark()
                    self._remark = ''
                    self._remarks.clear()
                    await self._interviewer('done', '')
                    if e.response.status == 'failed':
                        raise ConnectionError('the voice model could not answer')
                    if self._answer_next:
                        self._answer_next = False
                        await self._answer()
                case 'input_audio_buffer.speech_started':
                    await self._interrupt()
                case 'input_audio_buffer.committed':
                    self._waiting.add(e.item_id)
                    self._start_timer()
                case 'conversation.item.input_audio_transcription.completed':
                    if e.transcript.strip():
                        await self.on.transcript('candidate', e.transcript)
                    await self._heard(e.item_id)
                case 'conversation.item.input_audio_transcription.failed':
                    await self._heard(e.item_id)
                case 'response.function_call_arguments.done':
                    result, may_speak = await self.on.tool(e.name, json.loads(e.arguments or '{}'))
                    await self.session.conversation.item.create(
                        item={'type': 'function_call_output', 'call_id': e.call_id, 'output': result})
                    self._answer_next = self._answer_next or may_speak
                case 'error' if e.error.type != 'invalid_request_error':
                    raise ConnectionError(e.error.type)
        raise ConnectionError('voice session closed')

    async def _play(self, item_id: str, pcm: bytes) -> None:
        if item_id != self._item:
            self._item, self._sent_ms = item_id, 0
        self._sent_ms += len(pcm) // 2 * 1000 // OUTPUT_RATE
        await self.on.audio(pcm)

    async def _say_remark(self) -> None:
        """No real message followed, so the remark was the reply."""
        self._remark, held, self._remarks = '', self._remarks, []
        for item_id, part in held:
            if isinstance(part, bytes):
                await self._play(item_id, part)
            else:
                await self._interviewer('text', part)

    async def _interrupt(self) -> None:
        unheard = self.on.unheard_ms()
        if unheard <= 0 or not self._item:
            return
        await self.on.interrupted()
        # tell the model how much of its answer was really heard
        await self.session.conversation.item.truncate(item_id=self._item, content_index=0, audio_end_ms=max(0, self._sent_ms - unheard))

    # -- keep the transcript in spoken order ---------------------------------------------
    async def _interviewer(self, kind: str, text: str) -> None:
        if self._waiting:
            self._held.append((kind, text))
        elif kind == 'text':
            await self.on.transcript('interviewer', text)
        else:
            await self.on.turn_complete()

    async def _heard(self, item_id: str) -> None:
        self._waiting.discard(item_id)
        if not self._waiting:
            held, self._held = self._held, []
            for kind, text in held:
                await self._interviewer(kind, text)

    def _start_timer(self) -> None:
        async def give_up():
            await asyncio.sleep(WAIT_FOR_CANDIDATE_S)
            self._waiting.clear()
            await self._heard('')
        if self._release:
            self._release.cancel()
        self._release = asyncio.create_task(give_up())
