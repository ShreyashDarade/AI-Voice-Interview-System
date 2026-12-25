"""
Per-candidate calibration.

Webcams are rarely centred on the screen, people sit at different angles, and
some candidates' resting gaze is off-axis. Rather than applying universal angle
limits (a documented source of false positives in commercial proctors), we
learn each candidate's *own* neutral pose during the first seconds of a clean
session and measure deviation from it.
"""
from __future__ import annotations

from typing import Any, Mapping

import numpy as np

from ..framework.detector_helpers import mad

KEYS = ('yaw', 'pitch', 'gaze_h', 'gaze_v', 'area')


class Baseline:
    GIVE_UP_S = 25.0

    def __init__(self, duration_s: float = 6.0, min_samples: int = 6, max_yaw: float = 18.0, max_pitch: float = 22.0):
        self.duration_s = duration_s
        self.min_samples = min_samples
        self.max_yaw, self.max_pitch = max_yaw, max_pitch
        self._samples: dict[str, list[float]] = {k: [] for k in KEYS}
        self._start: float | None = None
        self._last: float | None = None
        self._waited, self._previous = 0.0, None                 # seconds with a face in view and no usable pose
        self.values: dict[str, float] = {}
        self.spread: dict[str, float] = {}
        self.ready = False

    # -- accumulation ---------------------------------------------------------
    def update(self, ts: float, features: Mapping[str, Any]) -> bool:
        if self.ready:
            self._follow(features)
            return True
        face = features.get('primary')
        if features.get('n_faces') != 1 or face is None:
            return False
        self._waited = min(self._waited + min(2.0, ts - self._previous if self._previous is not None else 0.5), 1e6)   # 0.5: one frame
        self._previous = ts
        if self._waited > self.GIVE_UP_S:
            # never looking at the screen must not switch the attention checks off: an ordinary, straight pose is assumed
            self.values, self.spread, self.ready = {k: 0.0 for k in KEYS}, {k: 0.0 for k in KEYS}, True
            return True
        # somebody who looks around during calibration must not teach us that looking around is normal
        if abs(face.yaw) > self.max_yaw or abs(face.pitch) > self.max_pitch or abs(face.gaze_h) > 0.45 or face.gaze_v < -0.45 or face.blink > 0.5:
            return False
        if self._last is not None and ts - self._last > 5.0:      # gap -> start over
            self._reset_samples()
        if self._start is None:
            self._start = ts
        self._last = ts
        for k in KEYS:
            self._samples[k].append(float(getattr(face, k)))
        if ts - self._start >= self.duration_s and len(self._samples['yaw']) >= self.min_samples:
            self._freeze()
        return self.ready

    def _reset_samples(self):
        self._samples = {k: [] for k in KEYS}
        self._start = self._last = None

    def _freeze(self):
        self.values = {k: float(np.median(v)) for k, v in self._samples.items()}
        self.spread = {k: mad(v) for k, v in self._samples.items()}
        self.ready = True

    def _follow(self, features: Mapping[str, Any]) -> None:
        """People shift in their chair. The neutral pose follows slowly, but only while they look about where it already is."""
        face = features.get('primary')
        if features.get('n_faces') != 1 or face is None or face.blink > 0.4:
            return
        if abs(face.yaw - self.values['yaw']) > 9 or abs(face.pitch - self.values['pitch']) > 8 or abs(face.gaze_h - self.values['gaze_h']) > 0.25:
            return
        for k in KEYS:
            moved = self.values[k] + 0.01 * (float(getattr(face, k)) - self.values[k])
            limit = {'yaw': self.max_yaw, 'pitch': self.max_pitch, 'gaze_h': 0.45, 'gaze_v': 0.45}.get(k, 1.0)
            self.values[k] = max(-limit, min(limit, moved))

    # -- persistence ----------------------------------------------------------
    def to_dict(self) -> dict:
        return {'ready': self.ready, 'values': self.values, 'spread': self.spread, 'waited': round(self._waited, 2)}

    @classmethod
    def from_dict(cls, d: Mapping | None, **kw) -> 'Baseline':
        b = cls(**kw)
        b._waited = float((d or {}).get('waited') or 0.0)     # or reconnecting every few seconds means never calibrating
        if d and d.get('ready'):
            b.values, b.spread, b.ready = dict(d['values']), dict(d.get('spread', {})), True
        return b

    def get(self, key: str, default: float = 0.0) -> float:
        return self.values.get(key, default)
