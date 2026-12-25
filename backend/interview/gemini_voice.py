"""Gemini Live. Sessions resume from a handle, so a reconnect continues the very same conversation."""
from __future__ import annotations

import time

from google import genai
from google.genai import types

from .voice_bridge import TOOLS, RestartRequested, VoiceBridge

VOICE = 'Aoede'
_MIC = 'audio/pcm;rate=16000'


class GeminiVoice(VoiceBridge):
    def open(self):
        client = genai.Client(api_key=self.api_key, http_options={'api_version': 'v1beta'})
        return client.aio.live.connect(model=self.model, config=types.LiveConnectConfig(
            response_modalities=['AUDIO'],
            system_instruction=types.Content(parts=[types.Part(text=self.system_prompt)]),
            speech_config=types.SpeechConfig(
                language_code=self.language,
                voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICE))),
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            session_resumption=types.SessionResumptionConfig(handle=self.handle or None),
            # without compression a session ends after 15 minutes
            context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()),
            realtime_input_config=types.RealtimeInputConfig(
                activity_handling=types.ActivityHandling.START_OF_ACTIVITY_INTERRUPTS,
                automatic_activity_detection=types.AutomaticActivityDetection(
                    # low sensitivity: people pause to think in interviews
                    start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_LOW,
                    end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_LOW,
                    prefix_padding_ms=100, silence_duration_ms=900)),
            tools=[types.Tool(function_declarations=[
                types.FunctionDeclaration(name=t, description=TOOLS[t][0], parameters_json_schema=TOOLS[t][1]) for t in self.tools])]))

    async def push_audio(self, pcm16: bytes) -> None:
        await self.session.send_realtime_input(audio=types.Blob(data=pcm16, mime_type=_MIC))

    async def push_note(self, text: str, *, answer: bool) -> None:
        await self.session.send_realtime_input(text=text)

    async def receive(self) -> None:
        restart_at: float | None = None
        while True:
            got = False
            async for msg in self.session.receive():          # ends after every model turn
                got = True
                if (u := msg.session_resumption_update) and u.resumable and u.new_handle:
                    self.handle = u.new_handle
                    await self.on.handle(u.new_handle)
                if msg.go_away is not None and restart_at is None:
                    restart_at = time.monotonic() + max(0.0, _seconds(msg.go_away.time_left) - 5)
                if msg.tool_call:
                    await self.session.send_tool_response(function_responses=[
                        types.FunctionResponse(id=c.id, name=c.name, response={'result': (await self.on.tool(c.name, dict(c.args or {})))[0]})
                        for c in msg.tool_call.function_calls or []])
                sc = msg.server_content
                if sc:
                    await self._content(sc)
                    # between turns is the least disruptive moment to move to a new connection
                    if restart_at is not None and (sc.turn_complete or time.monotonic() >= restart_at):
                        raise RestartRequested
            if not got:
                raise ConnectionError('voice session closed')

    async def _content(self, sc: types.LiveServerContent) -> None:
        if sc.input_transcription and sc.input_transcription.text:
            await self.on.transcript('candidate', sc.input_transcription.text)
        if sc.interrupted:
            await self.on.interrupted()
        for part in (sc.model_turn.parts or []) if sc.model_turn else []:
            if part.inline_data and part.inline_data.data:
                await self.on.audio(part.inline_data.data)
        if sc.output_transcription and sc.output_transcription.text:
            await self.on.transcript('interviewer', sc.output_transcription.text)
        if sc.turn_complete:
            await self.on.turn_complete()


def _seconds(value) -> float:
    try:
        return float(str(value or '0').rstrip('s'))
    except ValueError:
        return 0.0
