"""
One interview's conversation with a live voice model, whichever provider the organisation chose.

``VoiceBridge`` owns what every provider needs: reconnecting with backoff, keeping the latest microphone audio while it
does, and picking the conversation up again. A subclass opens a session, forwards audio and text, and translates the
provider's events into ``VoiceEvents``. Turn-taking and interruptions are the model's own; the browser cancels echo.
"""
from __future__ import annotations

import abc
import asyncio
import logging
import re
import time
from collections import deque
from dataclasses import dataclass
from typing import Awaitable, Callable

from django.conf import settings

from api import metrics
from llm.providers import KEY_REFUSED

logger = logging.getLogger(__name__)
RECONNECT_BUFFER_CHUNKS = 40              # about 4 s of microphone audio
OUTPUT_RATE = 24_000                      # PCM16 mono, for every provider
END_TOOL = 'end_interview'
EXERCISE_TOOL = 'open_exercise'
#: name -> (description, JSON schema of the arguments)
TOOLS = {
    END_TOOL: ('Call once, after you have said goodbye, when the interview is complete or the candidate asks to stop.',
               {'type': 'object', 'properties': {}}),
    EXERCISE_TOOL: ('Shows a coding exercise and an editor on the candidate\'s screen.',
                    {'type': 'object', 'properties': {'question': {'type': 'integer', 'description': 'Number of the question in your list'}},
                     'required': ['question']}),
}


class VoiceUnavailable(RuntimeError):
    """The model could not be reached after all retries, or its quota is used up."""


class VoiceKeyRefused(VoiceUnavailable):
    """The provider does not accept the key any more."""


_NO_QUOTA = re.compile(r'exceeded your current quota|insufficient_quota', re.I)      # retrying will not help


class RestartRequested(Exception):
    """The provider asked for a new connection."""


@dataclass
class VoiceEvents:
    audio: Callable[[bytes], Awaitable[None]]                    # 24 kHz PCM16 to play
    interrupted: Callable[[], Awaitable[None]]                   # drop audio that has not been played yet
    transcript: Callable[[str, str], Awaitable[None]]            # (speaker, text fragment)
    turn_complete: Callable[[], Awaitable[None]]
    handle: Callable[[str], Awaitable[None]]                     # new resumption handle to persist
    status: Callable[[str], Awaitable[None]]                     # "connected" | "reconnecting"
    tool: Callable[[str, dict], Awaitable[tuple[str, bool]]]     # (name, arguments) -> result for the model, may it speak now
    unheard_ms: Callable[[], int]                                # interviewer audio sent but not played yet


class VoiceBridge(abc.ABC):
    def __init__(self, *, api_key: str, model: str, system_prompt: str, language: str, events: VoiceEvents,
                 recap: Callable[[], Awaitable[str]], tools: tuple[str, ...] = (END_TOOL,), handle: str = '', resuming: bool = False):
        self.api_key, self.model, self.system_prompt, self.language = api_key, model, system_prompt, language
        self.tools = tools
        self.on, self._recap, self.handle, self._resuming = events, recap, handle, resuming
        self.session = None
        self._pending: deque[bytes] = deque(maxlen=RECONNECT_BUFFER_CHUNKS)
        self._notes: deque[tuple[str, bool]] = deque()

    # -- provider specific ------------------------------------------------------------
    @abc.abstractmethod
    def open(self):
        """Async context manager that yields a configured provider session."""

    @abc.abstractmethod
    async def push_audio(self, pcm16: bytes) -> None: ...

    @abc.abstractmethod
    async def push_note(self, text: str, *, answer: bool) -> None: ...

    @abc.abstractmethod
    async def receive(self) -> None:
        """Handle events until the session ends. Raise ``RestartRequested`` for an orderly reconnect."""

    # -- input ------------------------------------------------------------------------
    async def send_audio(self, pcm16: bytes) -> None:
        """PCM16 mono at 16 kHz."""
        if self.session is None:
            self._pending.append(pcm16)
            return
        try:
            await self.push_audio(pcm16)
        except Exception:                 # noqa: BLE001 - the receive loop notices the drop and reconnects
            self._pending.append(pcm16)

    async def say(self, note: str, *, answer: bool = False) -> None:
        """Give the interviewer an instruction the candidate does not hear. ``answer``: speak now, do not wait for the candidate."""
        if self.session is None:
            self._notes.append((note, answer))
        else:
            await self.push_note(note, answer=answer)

    # -- main loop ----------------------------------------------------------------------
    async def run(self, opening: str) -> None:
        """Hold the conversation until cancelled. Raises ``VoiceUnavailable`` when retries run out."""
        failures = 0
        first = opening if not self._resuming else ('' if self.handle else await self._recap())
        while True:
            connected_at = None
            try:
                async with asyncio.timeout(settings.VOICE_CONNECT_TIMEOUT_S) as limit:
                    async with self.open() as session:
                        limit.reschedule(None)
                        connected_at = time.monotonic()
                        metrics.VOICE_CONNECTS.labels('ok').inc()
                        self.session = session
                        await self.on.status('connected')
                        if first:
                            await self.push_note(first, answer=True)
                            first = ''
                        while self._notes:
                            note, answer = self._notes.popleft()
                            await self.push_note(note, answer=answer)
                        while self._pending:
                            await self.push_audio(self._pending.popleft())
                        await self.receive()
            except asyncio.CancelledError:
                raise
            except RestartRequested:
                logger.info('voice model asked for a reconnect')
            except Exception as exc:      # noqa: BLE001 - every SDK raises its own types
                logger.warning('voice connection failed: %s %s', type(exc).__name__, str(exc)[:200])
                metrics.VOICE_CONNECTS.labels('error').inc()
                if KEY_REFUSED.search(str(exc)) or getattr(getattr(exc, 'response', None), 'status_code', None) == 401:
                    raise VoiceKeyRefused('the key was refused') from None
                if _NO_QUOTA.search(str(exc)):
                    raise VoiceUnavailable('out of quota') from None
            finally:
                self.session = None
            # a connection that lasted counts as success, so only consecutive failures use up the budget
            failures = 0 if connected_at and time.monotonic() - connected_at > 20 else failures + 1
            if failures > settings.VOICE_MAX_RETRIES:
                raise VoiceUnavailable
            await self.on.status('reconnecting')
            if failures == 2:
                self.handle = ''          # it may have expired; a recap restores the context instead
            if not self.handle and not first and connected_at is not None or failures == 2 and not first:
                first = await self._recap()
            if failures:
                await asyncio.sleep(min(8.0, 0.5 * 2 ** (failures - 1)))


def build_bridge(provider: str, **kw) -> VoiceBridge:
    if provider == 'google':
        from .gemini_voice import GeminiVoice
        return GeminiVoice(**kw)
    if provider == 'openai':
        from .openai_voice import OpenAIVoice
        return OpenAIVoice(**kw)
    raise VoiceUnavailable(f'{provider} has no live voice')
