"""
A voice that is not the candidate's.

The comparison happens in ``interview.speaker_check`` (it needs the audio); this detector turns its reports, sent as
``speaker`` events, into signals. Only the server may report: a browser saying who is speaking proves nothing either way.
"""
from __future__ import annotations

from ..framework.detector_base import Event, EventDetector, register
from ..framework.signal_types import Category, Severity, Signal, Source


@register
class SecondVoiceDetector(EventDetector):
    name = 'second_voice'
    emits = ('second_voice',)
    handles = frozenset({'speaker'})

    def process(self, e: Event):
        if e.origin != 'server' or not e.data.get('other_voice'):
            return []
        details = {k: e.data[k] for k in ('similarity', 'speech_s') if k in e.data}
        return [Signal(kind='second_voice', category=Category.BEHAVIOR, severity=Severity.HIGH,
                       confidence=float(e.data.get('confidence', 0.0)), source=Source.AUDIO, ts=e.ts, details=details)]
