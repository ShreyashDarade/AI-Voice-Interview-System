# Real-time voice agent frameworks for the Gemini Live bridge (as of 25 December 2026)

## Which framework: LiveKit Agents, Pipecat, google-genai directly, or an alternative?

### Takeaway
**Recommendation: keep the custom Django Channels bridge, but rebuild its Gemini layer directly on `google-genai==3.12.0` (model `gemini-live-1`), delete the hand-written VAD and echo gate, and add reconnect plus context compression.** Pipecat is the runner-up (it runs under Daphne, tested here), but 1.19.0 does not handle GoAway and only adds value if a multi-provider pipeline is needed; LiveKit requires adopting an SFU and its client SDK.

### Cited Findings
Versions and requirements (PyPI, latest on 25 Dec 2026):

| Package | Version (date) | Python | Licence | Source |
|---|---|---|---|---|
| google-genai | 3.12.0 (18 Dec) | >=3.11 | Apache-2.0 | [PyPI](https://pypi.org/project/google-genai/3.12.0/) |
| pipecat-ai | 1.19.0 (18 Dec) | >=3.11 (3.13 classifier) | BSD-2-Clause | [PyPI](https://pypi.org/project/pipecat-ai/1.19.0/) |
| livekit-agents, livekit-plugins-google / -silero / -turn-detector | 1.9.7 (22 Dec) | agents >=3.10,<3.16; silero and turn-detector <3.15 | Apache-2.0 | [PyPI](https://pypi.org/project/livekit-agents/1.9.7/) |
| livekit (rtc SDK) | 1.4.0 (18 Dec), has win_amd64 wheel | >=3.9 | Apache-2.0 | [PyPI](https://pypi.org/project/livekit/1.4.0/) |
| google-adk | 2.17.1 (17 Dec) | >=3.11 | (PyPI licence field empty; classifier Apache) | [PyPI](https://pypi.org/project/google-adk/2.17.1/) |
| vocode | 0.1.113 (**June 2024**) | >=3.10,<4 | MIT | [PyPI](https://pypi.org/project/vocode/0.1.113/) |
| TEN framework | 0.11.77 (24 Nov, GitHub release) | n/a (Docker-first) | Apache-2.0 **with extra restrictions** | [releases](https://github.com/TEN-framework/ten-framework/releases), [LICENSE](https://github.com/TEN-framework/ten-framework/blob/main/LICENSE) |

- Resolution check done here (`uv pip compile`, Python 3.13, Windows) against Django 6.1, Channels 4.3, Daphne 4.2, NumPy 2.5, mediapipe 1.x, opencv-headless: google-genai 3.12.0, pipecat-ai[google,websocket] 1.19.0 and livekit-agents[google,silero] 1.9.7 all resolved. Pipecat pulls in `opencv-contrib-python` next to `opencv-python-headless` (two `cv2` distributions, a conflict risk for the proctoring code). Compile resolved `livekit` 1.3.0 with agents 1.9.7, not 1.4.0.
- google-genai 3.0.0 (6 Nov 2026) is breaking: the default Developer API version changed from `v1beta` to `v1`, and **the Live API is not available on `v1`**, so `api_version="v1beta"` must be set; `httpx2` replaced `httpx` as default. — [CHANGELOG](https://github.com/googleapis/python-genai/blob/main/CHANGELOG.md)
- google-genai `session.receive()` yields one model turn then returns (ends on `turn_complete`, or on `interaction_status == IDLE` when the server sends a status), so callers must loop. Source: `google/genai/live.py` in the [3.12.0 wheel](https://pypi.org/project/google-genai/3.12.0/#files).
- **Pipecat 1.19.0** `GeminiLiveLLMService`: default model `models/gemini-live-1`; reconnects with the session-resumption handle after a dropped connection (with a consecutive-failure cap); compression is disabled by default. Source: `pipecat/services/google/gemini_live/llm.py` in the [wheel](https://pypi.org/project/pipecat-ai/1.19.0/#files) and [docs](https://docs.pipecat.ai/server/services/s2s/gemini-live). That file contains **no `go_away` handling** (zero matches), so reconnection is reactive only.
- **LiveKit** plugin: default model is still `gemini-2.5-flash-native-audio-preview-12-2025`; lists `gemini-live-1`, `gemini-4-live`, 3.8 and 3.1 models; server VAD by default, optional LiveKit turn detector. — [docs](https://docs.livekit.io/agents/models/realtime/plugins/gemini/). Source code exposes `session_resumption` and `context_window_compression`; on GoAway it closes and restarts the session, with a source comment "this isn't a seamless reconnection just yet" (`realtime/realtime_api.py`, [wheel](https://pypi.org/project/livekit-plugins-google/1.9.7/#files)). It defaults to `v1beta`.
- **LiveKit infrastructure**: needs a `livekit-server` SFU; v1.14.1 (16 Dec) ships Windows amd64/arm64 binaries ([releases](https://github.com/livekit/livekit/releases)); `livekit-server --dev` runs locally on 7880 with dev keys ([local docs](https://docs.livekit.io/transport/self-hosting/local/)). Production needs a domain with trusted TLS, ports 7880/7881 and UDP 50000-60000, optional TURN; Redis is "recommended for production" rather than required for one node ([deployment](https://docs.livekit.io/transport/self-hosting/deployment/)).
- **Google ADK** 2.17.1 handles resumption handles and, on GoAway, raises an internal reconnect sentinel (`google/adk/live/_live_llm_flow.py`, [wheel](https://pypi.org/project/google-adk/2.17.1/#files)); `RunConfig` exposes `session_resumption` and `context_window_compression` ([ADK guide](https://adk.dev/live/dev-guide/part4/)). It requires `websockets>=15.0.1,<16`, `fastapi>=0.133`, `starlette>=1.3.1`, `google-genai>=2.34,<4` ([PyPI](https://pypi.org/project/google-adk/2.17.1/)). A user-reported issue describes persistent 1011 disconnects with resumption and compression enabled ([adk-python #3918](https://github.com/google/adk-python/issues/3918); not verified, age unknown).
- **TEN**: the quick start uses Docker, Node.js and Agora App ID/certificate ([README](https://github.com/TEN-framework/ten-framework)); its licence forbids deployments that compete with Agora and restricts hosting on end-user devices ([LICENSE](https://github.com/TEN-framework/ten-framework/blob/main/LICENSE)).
- **Vocode**: last PyPI release June 2024; repo last pushed Nov 2024 ([GitHub](https://github.com/vocodedev/vocode-core)).

### Inferences
- Direct SDK is the least change: the app has one provider, an existing WebSocket protocol shared with proctoring frames, and only needs about 100 lines (reconnect, compression, interrupted forwarding). No new infrastructure; Redis stays only for Channels with multiple workers.
- LiveKit is the right move only if WebRTC transport (packet-loss tolerance, better echo handling) becomes a requirement; it means a new browser SDK, a separate agent worker process and an SFU.
- ADK adds an agent/session layer the app already has in Django.
- Do not use Vocode (stale) or TEN (licence, Agora dependency).
- Repo observations (read-only): `backend/requirements.txt` pins `google-genai>=2.28,<3`; `config/settings.py` defaults `GEMINI_MODEL` to the 2.5 preview (deprecated, see below); `interview/gemini_live.py` drops mic audio while `ai_is_speaking`, only reports GoAway as an error, sends no compression config, and leaves `ai_is_speaking` False at `turn_complete` while the browser may still be playing buffered audio.

### Gaps
- No call was made to the real Gemini API (no key used), so model behaviour, audio quality and server acceptance of the config are unverified.
- LiveKit and ADK were not installed or run; their claims come from docs and wheel source.

## Can Pipecat run inside or alongside Django Channels with a custom WebSocket transport/serializer?

### Takeaway
Yes. Least risky: do not write a custom transport or go through a Channels consumer; route one WebSocket path in `ProtocolTypeRouter` to a raw ASGI function that wraps the scope in a Starlette `WebSocket` and hands it to Pipecat's `FastAPIWebsocketTransport` with a custom `FrameSerializer`. This was run successfully under Daphne.

### Cited Findings
- `FastAPIWebsocketTransport` takes a `fastapi`/Starlette `WebSocket`; `FrameSerializer.serialize/deserialize` return **lists** in 1.19.0; `PipelineTask`/`PipelineRunner` are deprecated in favour of `PipelineWorker`/`WorkerRunner`. Source: [pipecat-ai 1.19.0 wheel](https://pypi.org/project/pipecat-ai/1.19.0/#files); [transport docs](https://docs.pipecat.ai).
- Live test run here (Python 3.13.12, Windows, Daphne 4.2, Channels 4.3, pipecat-ai 1.19.0, loopback processor instead of Gemini): 32,000 bytes of PCM16 sent, 32,000 received; on client disconnect the worker was cancelled and the runner finished.

Tested code (loopback; replace `Loopback` with the Gemini service and context aggregators):

```python
import django
from django.conf import settings
settings.configure(ALLOWED_HOSTS=['*']); django.setup()
from channels.routing import ProtocolTypeRouter
from django.core.asgi import get_asgi_application
from starlette.websockets import WebSocket
from pipecat.frames.frames import InputAudioRawFrame, OutputAudioRawFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.serializers.base_serializer import FrameSerializer
from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams, FastAPIWebsocketTransport
from pipecat.workers.runner import WorkerRunner

class PCMSerializer(FrameSerializer):
    async def serialize(self, frame):
        return [frame.audio] if isinstance(frame, OutputAudioRawFrame) else []
    async def deserialize(self, data):
        if isinstance(data, bytes):
            return [InputAudioRawFrame(audio=data, sample_rate=16000, num_channels=1)]
        return []

class Loopback(FrameProcessor):
    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            frame = OutputAudioRawFrame(audio=frame.audio, sample_rate=16000, num_channels=1)
        await self.push_frame(frame, direction)

async def voice_app(scope, receive, send):
    ws = WebSocket(scope, receive, send)
    await ws.accept()
    transport = FastAPIWebsocketTransport(ws, FastAPIWebsocketParams(
        audio_in_enabled=True, audio_out_enabled=True, add_wav_header=False,
        audio_in_sample_rate=16000, audio_out_sample_rate=16000, serializer=PCMSerializer()))
    worker = PipelineWorker(Pipeline([transport.input(), Loopback(), transport.output()]),
        params=PipelineParams(audio_in_sample_rate=16000, audio_out_sample_rate=16000), enable_rtvi=False)
    @transport.event_handler("on_client_disconnected")
    async def gone(t, w):
        await worker.cancel()
        print("disconnected, cancelled", flush=True)
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    await runner.run()
    print("runner finished", flush=True)

http = get_asgi_application()
async def ws_router(scope, receive, send):
    if scope["path"] == "/ws/voice/":
        return await voice_app(scope, receive, send)
    await send({"type": "websocket.close"})

application = ProtocolTypeRouter({"http": http, "websocket": ws_router})
```

### Inferences
- Wrap `ws_router` in the project's existing `OriginValidator`/`AllowedHostsOriginValidator` and check the signed candidate token before `ws.accept()`; bypassing the consumer bypasses its auth.
- `handle_sigint=False` is needed so Pipecat does not take over Daphne's signals.
- The cost is that `ProctorMixin` logic in the Channels consumer would have to be re-attached to this path (serializer or a second socket). Moving proctoring JPEGs to their own WebSocket is the cleaner split.
- Running Pipecat as a separate process is the other option, at the price of a second server and shared auth.

### Gaps
- The test did not include `GeminiLiveLLMService`, VAD, interruption or load.

## Which VAD / turn detection, and should barge-in be delegated to Gemini with browser echo cancellation?

### Takeaway
Use Gemini Live's server-side automatic activity detection and delete the NumPy VAD/noise gate. Delegate barge-in to Gemini: keep streaming the mic while the model speaks, use `echoCancellation: true`, and flush the browser playback queue on `interrupted`.

### Cited Findings
- Automatic VAD is on by default; fields: `disabled`, `start_of_speech_sensitivity`, `end_of_speech_sensitivity`, `prefix_padding_ms`, `silence_duration_ms`; recommended silence 500-800 ms (server default about 800 ms); 100-200 ms splits utterances. — [capabilities guide](https://aistudio.google.com/docs/live-api/capabilities)
- On interruption the server cancels generation and sends `server_content.interrupted`; the client must discard queued audio. Send 20-40 ms chunks; use browser AEC (the guide says "Use WebRTC with browser acoustic echo cancellation"); without AEC or headphones playback can be transcribed as user speech. — [best practices](https://aistudio.google.com/docs/live-api/best-practices)
- Send `audio_stream_end=True` when the mic is paused over a second. Optional hybrid VAD: client VAD sends `audio_stream_end` to end the turn sooner, server VAD remains the fallback. Fully manual VAD (`disabled=True` + `activity_start/end`) loses server pre-roll and silence tolerance. — [capabilities](https://aistudio.google.com/docs/live-api/capabilities)
- **silero-vad** 6.3 (MIT) lists `torch>=1.12.0` as an unconditional dependency, ONNX via extra ([PyPI](https://pypi.org/project/silero-vad/6.3/), [repo](https://github.com/snakers4/silero-vad)). Pipecat ships its own Silero analyzer and depends on onnxruntime, not torch, in the base install ([PyPI](https://pypi.org/project/pipecat-ai/1.19.0/)).
- **TEN VAD** (`ten-vad` 1.0.6.10): Python bindings "optimized for Linux x64", Windows via prebuilt libs; licence not a standard SPDX one. — [README](https://github.com/TEN-framework/ten-vad), [PyPI](https://pypi.org/project/ten-vad/)
- **WebRTC VAD**: original `webrtcvad` last released 2017 ([PyPI](https://pypi.org/project/webrtcvad/)); maintained fork `webrtcvad-wheels` 2.0.14.post1 has cp313 Windows wheels ([PyPI](https://pypi.org/project/webrtcvad-wheels/)).
- **Smart Turn v3.2** (BSD-2): audio-native end-of-turn model, 23 languages including Hindi and Marathi, 8 MB int8 CPU build, about 10-100 ms, used alongside Silero. — [repo](https://github.com/pipecat-ai/smart-turn)

### Inferences
- For interviews, long thinking pauses are normal: start at `silence_duration_ms=700`, low start and end sensitivity, then tune from real recordings. These values are a starting point, not a documented optimum.
- A local VAD is only worth adding (hybrid mode, or Smart Turn via Pipecat) if measured turn-taking is poor. For a client-side "speaking" indicator, an AudioWorklet level meter is enough.
- Transcripts plus the server `interrupted` flag replace the current `_user_is_speaking` state machine.

### Gaps
- How well Chrome's AEC cancels audio played through Web Audio (rather than a WebRTC track) was not verified; test on laptop speakers, and recommend headphones as a fallback.

## Gemini Live: models, lifetime, GoAway, resumption, compression, config, languages, voices, and google-genai code

### Takeaway
Use `gemini-live-1` (GA 16 Dec 2026) on `BidiGenerateContent`. Compression is mandatory for interviews over 15 minutes, and each connection lasts about 60 minutes, so reconnect with the resumption handle.

### Cited Findings
Models ([deprecations](https://aistudio.google.com/docs/deprecations), [overview](https://aistudio.google.com/docs/live-api)):
- GA: `gemini-live-1` (16 Dec 2026), `gemini-4-live` (2 Dec), `gemini-4-live-translate`, `gemini-transcribe-live-1`, `gemini-3.8-live`, `gemini-3.8-live-extended-thinking` (replacement `gemini-live-1`). `gemini-live-duplex-1`: Live Interactions API only.
- Preview: `gemini-3.1-flash-live-preview`; `gemini-2.5-flash-native-audio-preview-12-2025` (**shutdown 31 March 2027**, replacement `gemini-live-1`). `gemini-2.0-flash-live-001` and `gemini-live-2.5-flash-preview` shut down Dec 2025.
- `gemini-live-1` is "now the recommended production Live model"; `gemini-4-live` remains for existing BidiGenerateContent integrations ([model page](https://aistudio.google.com/docs/models/gemini-4-live)).
- `gemini-live-1`: 131,072 input / 65,536 output tokens; paid audio $3.00/M in (~$0.005/min), $12.00/M out ($0.018/min) ([model page](https://aistudio.google.com/docs/models/gemini-live-1)). Proactive audio is always on, so input is billed the whole time the session listens ([best practices](https://aistudio.google.com/docs/live-api/best-practices)).

Lifetime and resumption ([session management](https://aistudio.google.com/docs/live-api/session-management)):
- Without compression: 15 min audio-only, **2 min audio+video**. With compression: unlimited.
- Connection lifetime about 60 min on live-1 / 4-live (GoAway about 57 min); about 10 min on earlier models. `go_away.time_left` gives remaining time.
- 120 s with no client input closes with 1008 and **no GoAway**; WebSocket pings do not count.
- Handles: valid 2 h (4-live and earlier); live-1 state evicted after **1 h** with no connected client. `transparent=True` rejected on live-1.
- Docs note: the Live Interactions API has different reconnection mechanics; the above applies to `BidiGenerateContent` (what `client.aio.live` uses).

Behaviour differences on `gemini-live-1` ([capabilities](https://aistudio.google.com/docs/live-api/capabilities)):
- `send_client_content` accepts `role="user"` only; `history_config` rejected. `thinking_level` MINIMAL default; `thinking_budget` rejected. `enable_affective_dialog` is 2.5-only. `proactive_audio: false` returns an error; `proactive_video` optional.
- Native audio models return `AUDIO` only; use transcription for text. Input raw PCM16 LE, 16 kHz native; output 24 kHz. Video max 1 FPS JPEG/PNG.
- `realtime_input_config`: `automatic_activity_detection`, `activity_handling` (`START_OF_ACTIVITY_INTERRUPTS` default, `NO_INTERRUPTION`), `turn_coverage`. The docs say the default coverage for most models is `TURN_INCLUDES_AUDIO_ACTIVITY_AND_ALL_VIDEO`; the SDK docstring says unspecified means `TURN_INCLUDES_ONLY_ACTIVITY` (conflict).
- Languages: 70+ (99 entries with variants), including `en-US`, `en-GB`, `en-IN`, `hi`, `ta`, `te`. Models switch languages naturally; restrict through the system instruction ("RESPOND IN X...", [best practices](https://aistudio.google.com/docs/live-api/best-practices)). Without `language_code`, voices default to `en-US` conditioning.
- Voices: 2,000+ preset on live-1 and 4-live (30 on others); default `Zephyr`; `Kore` is used in the official example; list with `client.voices.list(type_=["prebuilt"])`.

### Code: config and reconnecting bridge (google-genai 3.12.0)
Verified here against a local stand-in socket (not the real API) with google-genai 3.12.0 and 2.34.0 on Python 3.13: URL used `v1beta`; the setup message carried the model, compression, VAD and resumption fields; after a GoAway the bridge reconnected with handle `h1`, and after a forced 1011 close with `h2`. The check overrode two private client attributes to use plain `ws://`.

```python
import asyncio
import logging

from google import genai
from google.genai import types

log = logging.getLogger(__name__)

MODEL = "gemini-live-1"


def build_config(system_prompt: str, voice: str, language: str, handle: str | None) -> types.LiveConnectConfig:
    return types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=types.Content(parts=[types.Part(text=system_prompt)]),
        speech_config=types.SpeechConfig(
            language_code=language,
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
            ),
        ),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        session_resumption=types.SessionResumptionConfig(handle=handle),
        context_window_compression=types.ContextWindowCompressionConfig(
            sliding_window=types.SlidingWindow()
        ),
        realtime_input_config=types.RealtimeInputConfig(
            activity_handling=types.ActivityHandling.START_OF_ACTIVITY_INTERRUPTS,
            automatic_activity_detection=types.AutomaticActivityDetection(
                disabled=False,
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_LOW,
                end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_LOW,
                prefix_padding_ms=100,
                silence_duration_ms=700,
            ),
        ),
    )


class LiveBridge:
    """One interview. Survives GoAway and dropped sockets by resuming with the last handle.

    emit(kind, data): "audio" (24 kHz PCM16 bytes), "interrupted", "turn_complete",
    "candidate" / "interviewer" (transcript text), "handle" (persist it).
    """

    def __init__(self, client: genai.Client, emit, *, system_prompt, voice="Kore",
                 language="en-US", model=MODEL, handle=None):
        self.client, self.emit, self.model = client, emit, model
        self.system_prompt, self.voice, self.language = system_prompt, voice, language
        self.handle = handle
        self.session = None
        self.closed = False

    async def send_audio(self, pcm16_16k: bytes) -> None:
        session = self.session
        if session is None:  # reconnecting: drop this 20-40 ms chunk
            return
        try:
            await session.send_realtime_input(
                audio=types.Blob(data=pcm16_16k, mime_type="audio/pcm;rate=16000")
            )
        except Exception:  # the receive loop owns reconnection
            log.debug("audio dropped during reconnect", exc_info=True)

    async def run(self, opening_prompt: str) -> None:
        failures = 0
        while not self.closed:
            try:
                config = build_config(self.system_prompt, self.voice, self.language, self.handle)
                async with self.client.aio.live.connect(model=self.model, config=config) as session:
                    self.session = session
                    if self.handle is None:
                        await session.send_client_content(
                            turns=types.Content(role="user", parts=[types.Part(text=opening_prompt)]),
                            turn_complete=True,
                        )
                    await self._receive(session)
                failures = 0
            except asyncio.CancelledError:
                raise
            except Exception:
                failures += 1
                log.warning("Live connection lost (%d)", failures, exc_info=True)
                if failures >= 5:
                    raise
                await asyncio.sleep(min(2 ** (failures - 1), 8))
            finally:
                self.session = None

    async def _receive(self, session) -> None:
        """Return when it is time to move to a new connection."""
        loop = asyncio.get_running_loop()
        go_away = False
        try:
            async with asyncio.timeout(None) as deadline:
                while not self.closed:
                    async for msg in session.receive():  # ends after each model turn
                        update = msg.session_resumption_update
                        if update and update.resumable and update.new_handle:
                            self.handle = update.new_handle
                            await self.emit("handle", self.handle)
                        if msg.go_away and not go_away:
                            go_away = True
                            left = float((msg.go_away.time_left or "0s").rstrip("s"))
                            # leave at the next turn boundary, at the latest 5 s before the cut
                            deadline.reschedule(loop.time() + max(left - 5, 0))
                        sc = msg.server_content
                        if not sc:
                            continue
                        if sc.interrupted:
                            await self.emit("interrupted", None)
                        for part in (sc.model_turn.parts if sc.model_turn else None) or []:
                            if part.inline_data and part.inline_data.data:
                                await self.emit("audio", part.inline_data.data)
                        if sc.input_transcription and sc.input_transcription.text:
                            await self.emit("candidate", sc.input_transcription.text)
                        if sc.output_transcription and sc.output_transcription.text:
                            await self.emit("interviewer", sc.output_transcription.text)
                        if sc.turn_complete:
                            await self.emit("turn_complete", None)
                    if go_away:
                        return
        except TimeoutError:
            if not go_away:
                raise
```

Usage: `client = genai.Client(api_key=..., http_options={"api_version": "v1beta"})`; `task = asyncio.create_task(LiveBridge(client, emit, system_prompt=...).run("Begin the interview."))`; feed 16 kHz PCM16 to `send_audio`; on teardown set `closed = True` and cancel the task.

### Inferences
- Migration checklist: bump the pin to `google-genai>=3.12,<4`; set `api_version="v1beta"`; set `GEMINI_MODEL=gemini-live-1`; check that the configured voice (`Aoede`) is accepted; forward `interrupted` to the browser; remove the `ai_is_speaking` drop.
- Do not send proctoring JPEGs to Gemini (cost, and the 2-minute limit without compression); keep them on the server-side proctoring path.
- Persist the handle per interview. If a stored handle is older than 1 h (or repeatedly fails), clear it and start a new session seeded with a transcript summary in the system instruction; the code above does not do this and raises after 5 consecutive failures.
- An exception raised inside `emit` also triggers a reconnect; make `emit` handle browser-socket errors itself.
- `gemini-live-1` is nine days old; keep the model id in an env var with `gemini-4-live` as the fallback.

### Gaps
- Whether `Aoede` remains a valid voice on live-1 was not confirmed.
- Default compression trigger/target token values were not found in the fetched docs.
- Real-API behaviour (GoAway timing, resumption mid-generation, VAD values) is untested; `go_away.time_left` format is assumed to be a duration string ending in `s` (SDK types it as `str`).
