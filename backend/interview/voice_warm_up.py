"""
Loads everything the first interview would otherwise load itself. The libraries of the voice providers alone take many seconds on a busy machine,
and while Python loads them it does nothing else: the interviewer would be late, and every other interview on this server would stand still.
"""
from __future__ import annotations

import logging

import numpy as np

logger = logging.getLogger(__name__)
_ready = False


def warm_up() -> None:
    global _ready
    try:
        from google import genai
        from openai import AsyncOpenAI

        from . import audio_recorder, gemini_voice, openai_voice  # noqa: F401
        from .speaker_check import RATE, SpeakerCheck
        from .speech_detector import SpeechDetector
        # clients read the certificates of this computer, and load their realtime part on first use; nothing is sent
        AsyncOpenAI(api_key='-').realtime.connect(model='-')
        genai.Client(api_key='-').aio.live  # noqa: B018
        SpeechDetector().feed(bytes(3200))
        try:
            SpeakerCheck().embed(np.zeros(3 * RATE, np.float32))
        except FileNotFoundError:
            pass                                   # reported when an interview starts; it runs without
        logger.info('voice ready')
    except Exception:                              # noqa: BLE001 - an interview that starts now loads the rest itself
        logger.exception('voice could not be prepared')
    _ready = True


def is_warm() -> bool:
    return _ready
