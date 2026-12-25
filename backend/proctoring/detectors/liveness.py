"""
Presentation attack check: a printed photo or a replayed screen in front of the camera instead of a person.

The model behind the ``liveness`` feature judges single frames and is wrong often enough that one frame, or a few, mean
nothing. A signal needs most of the recent samples to agree over a sustained period, and it only ever flags the session
for a person to look at.
"""
from __future__ import annotations

from collections import deque

from ..framework.detector_base import FrameContext, FrameDetector, register
from ..framework.detector_helpers import Sustained, SlidingHits, clamp01
from ..framework.signal_types import Category, Severity, Signal, Source


@register
class LivenessDetector(FrameDetector):
    name = 'liveness'
    emits = ('spoof_suspected',)
    requires = frozenset({'liveness'})

    def __init__(self, config=None):
        super().__init__(config)
        self.every_s = self.config.get('every_s', 2.0)
        self.threshold = self.config.get('threshold', 0.3)          # probability of "live" below this is a hit
        self.min_duration_s = self.config.get('min_duration_s', 10.0)
        self.max_pose = self.config.get('max_pose_deg', 25.0)
        self.min_brightness = self.config.get('min_brightness', 40.0)
        window, min_hits = self.config.get('window', 8), self.config.get('min_hits', 6)
        self._hits = SlidingHits(window, min_hits)
        self._recent: deque = deque(maxlen=window)
        # a gap means the face left or the camera dropped; hits from before it prove nothing about now
        self._since = Sustained(max_gap_s=self.every_s * 4, off_grace_s=self.every_s * 2)
        self._last_ts = -1e9

    def hints(self, ts: float) -> dict:
        return {'want_liveness': ts - self._last_ts >= self.every_s}

    def reset(self):
        self._hits.clear()
        self._recent.clear()
        self._since.reset()

    def process(self, ctx: FrameContext):
        score, face, ts = ctx.get('liveness'), ctx.get('primary'), ctx.frame.ts
        if score is None or face is None or ts - self._last_ts < self.every_s:
            return []
        # turned, dim or shared frames are where the model is least reliable
        if (ctx.get('n_faces') != 1 or abs(face.yaw) > self.max_pose or abs(face.pitch) > self.max_pose
                or (ctx.get('meta') or {}).get('brightness', 128) < self.min_brightness):
            return []
        if self._last_ts > 0 and ts - self._last_ts > self.every_s * 4:
            self.reset()
        self._last_ts = ts
        hit = score < self.threshold
        self._recent.append(score)
        enough = self._hits.push(hit)
        duration = self._since.update(hit, ts)
        if not (enough and hit and duration >= self.min_duration_s):
            return []
        mean = sum(self._recent) / len(self._recent)
        return [Signal(kind='spoof_suspected', category=Category.TAMPERING, severity=Severity.HIGH,
                       confidence=clamp01(0.6 + 0.3 * (self._hits.count / len(self._recent)) * (1 - mean)),
                       source=Source.VISION, ts=ts, capture_evidence=True,
                       details={'live_probability': round(mean, 3), 'hits': self._hits.count,
                                'samples': len(self._recent), 'duration_s': round(duration, 1)})]
