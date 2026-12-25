"""
Policy = every tunable decision in one immutable, serialisable object.

Three presets (lenient / standard / strict) plus per-session overrides and
accommodations. The policy that was in force is stored with every session so a
verdict is always reproducible and explainable.
"""
from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field, replace
from typing import Any, Mapping

from .signal_types import Action, Category, Severity


POLICY_VERSION = '2026.12.4'


@dataclass(frozen=True)
class Rule:
    """How the risk engine treats one signal kind."""
    category: Category
    severity: Severity
    weight: float                 # points at confidence 1.0
    cooldown_s: float = 20.0      # same kind counted at most once per cooldown
    min_confidence: float = 0.5
    strike: bool = False          # counts towards max_strikes
    action: Action = Action.NONE  # hard override: minimum action when counted
    hint: str = ''                # candidate-facing, non-revealing guidance


# Candidate-facing hints are deliberately generic: they tell a person what to
# fix without teaching an adversary the thresholds.
_H_PRESENCE = 'Please make sure only you are visible and your face is clearly in frame.'
_H_ATTENTION = 'Please keep your attention on the interview screen.'
_H_ENV = 'Please remove other devices and reference materials from view.'
_H_DEVICE = 'Please stay in the interview window and avoid switching applications.'
_H_FEED = 'We could not verify your camera feed. Please use a standard, unmodified camera.'
_H_SCREEN = 'Please share your entire screen for the whole interview.'
_H_SIDE = 'Please check that your phone is still filming your desk.'
_H_VIDEO = 'Please improve your lighting and camera position.'


def _r(cat, sev, weight, **kw):
    return Rule(category=cat, severity=sev, weight=weight, **kw)


C, S, A = Category, Severity, Action

BASE_RULES: dict[str, Rule] = {
    # ---- presence ---------------------------------------------------------
    'face_missing':        _r(C.PRESENCE, S.MEDIUM, 14, cooldown_s=15, strike=True, hint=_H_PRESENCE),
    'multiple_faces':      _r(C.PRESENCE, S.HIGH, 30, cooldown_s=20, strike=True, hint=_H_PRESENCE),
    'additional_person':   _r(C.PRESENCE, S.MEDIUM, 18, cooldown_s=30, hint=_H_PRESENCE),
    'face_out_of_frame':   _r(C.PRESENCE, S.LOW, 4, cooldown_s=30, min_confidence=0.6, hint=_H_PRESENCE),
    # ---- attention --------------------------------------------------------
    'gaze_off_screen':     _r(C.ATTENTION, S.LOW, 6, cooldown_s=20, hint=_H_ATTENTION),
    'attention_wandering': _r(C.ATTENTION, S.LOW, 7, cooldown_s=30, hint=_H_ATTENTION),
    'head_turned_away':    _r(C.ATTENTION, S.LOW, 7, cooldown_s=20, hint=_H_ATTENTION),
    'looking_down':        _r(C.ATTENTION, S.MEDIUM, 8, cooldown_s=20, hint=_H_ATTENTION),
    'reading_pattern':     _r(C.ATTENTION, S.MEDIUM, 16, cooldown_s=60, min_confidence=0.6, hint=_H_ATTENTION),
    'periodic_glance':     _r(C.ATTENTION, S.MEDIUM, 14, cooldown_s=90, min_confidence=0.6, hint=_H_ATTENTION),
    # ---- environment ------------------------------------------------------
    'phone_detected':      _r(C.ENVIRONMENT, S.HIGH, 28, cooldown_s=30, strike=True, hint=_H_ENV),
    'reference_material':  _r(C.ENVIRONMENT, S.MEDIUM, 14, cooldown_s=45, strike=True, hint=_H_ENV),
    'camera_blocked':      _r(C.ENVIRONMENT, S.HIGH, 22, cooldown_s=20, strike=True, hint=_H_VIDEO),
    'poor_video_quality':  _r(C.ENVIRONMENT, S.LOW, 3, cooldown_s=60, min_confidence=0.6, hint=_H_VIDEO),
    # ---- identity ---------------------------------------------------------
    'identity_changed':    _r(C.IDENTITY, S.CRITICAL, 60, cooldown_s=60, min_confidence=0.7,
                              strike=True, action=A.FLAG, hint=_H_PRESENCE),
    'identity_mismatch':   _r(C.IDENTITY, S.CRITICAL, 45, cooldown_s=1800, min_confidence=0.7,
                              strike=True, action=A.FLAG, hint=_H_PRESENCE),
    # ---- tampering --------------------------------------------------------
    'frozen_feed':         _r(C.TAMPERING, S.HIGH, 25, cooldown_s=30, strike=True, hint=_H_FEED),
    'static_image_suspected': _r(C.TAMPERING, S.HIGH, 30, cooldown_s=60, min_confidence=0.65,
                                 strike=True, action=A.FLAG, hint=_H_FEED),
    'feed_loop_suspected': _r(C.TAMPERING, S.CRITICAL, 40, cooldown_s=120, min_confidence=0.7,
                              strike=True, action=A.FLAG, hint=_H_FEED),
    'frame_timing_anomaly': _r(C.TAMPERING, S.MEDIUM, 8, cooldown_s=60, hint=_H_FEED),
    'virtual_camera':      _r(C.TAMPERING, S.HIGH, 35, cooldown_s=300, min_confidence=0.6,
                              strike=True, action=A.FLAG, hint=_H_FEED),
    'camera_changed':      _r(C.TAMPERING, S.MEDIUM, 12, cooldown_s=60, hint=_H_FEED),
    # a weak classifier: low weight, seldom counted again, a person decides
    'spoof_suspected':     _r(C.TAMPERING, S.HIGH, 20, cooldown_s=600, min_confidence=0.6, action=A.FLAG, hint=_H_FEED),
    'client_integrity':    _r(C.TAMPERING, S.HIGH, 25, cooldown_s=60, min_confidence=0.6, action=A.FLAG),
    'video_missing':       _r(C.TAMPERING, S.HIGH, 22, cooldown_s=30, strike=True, hint=_H_FEED),
    'client_silent':       _r(C.TAMPERING, S.MEDIUM, 12, cooldown_s=60, hint=_H_DEVICE),
    # ---- device / browser telemetry --------------------------------------
    'tab_hidden':          _r(C.DEVICE, S.MEDIUM, 14, cooldown_s=10, strike=True, hint=_H_DEVICE),
    'window_blur':         _r(C.DEVICE, S.LOW, 6, cooldown_s=10, hint=_H_DEVICE),
    'fullscreen_exit':     _r(C.DEVICE, S.MEDIUM, 12, cooldown_s=10, strike=True, hint=_H_DEVICE),
    'clipboard_paste':     _r(C.DEVICE, S.MEDIUM, 12, cooldown_s=5, hint=_H_DEVICE),
    'clipboard_copy':      _r(C.DEVICE, S.LOW, 5, cooldown_s=5, hint=_H_DEVICE),
    'context_menu':        _r(C.DEVICE, S.INFO, 1, cooldown_s=5, min_confidence=0.0),
    'devtools_open':       _r(C.DEVICE, S.MEDIUM, 12, cooldown_s=60, min_confidence=0.6, hint=_H_DEVICE),
    'multiple_displays':   _r(C.DEVICE, S.MEDIUM, 14, cooldown_s=300, hint=_H_ENV),
    'remote_access_suspected': _r(C.DEVICE, S.HIGH, 24, cooldown_s=300, min_confidence=0.6,
                                  action=A.FLAG, hint=_H_DEVICE),
    'blocked_shortcut':    _r(C.DEVICE, S.LOW, 4, cooldown_s=10, hint=_H_DEVICE),
    'screen_share_stopped': _r(C.DEVICE, S.HIGH, 20, cooldown_s=30, strike=True, hint=_H_SCREEN),
    'screen_share_partial': _r(C.DEVICE, S.MEDIUM, 10, cooldown_s=60, hint=_H_SCREEN),
    'side_camera_missing': _r(C.DEVICE, S.MEDIUM, 8, cooldown_s=60, hint=_H_SIDE),
    'device_changed':      _r(C.DEVICE, S.MEDIUM, 15, cooldown_s=300, hint=_H_DEVICE),
    'concurrent_session':  _r(C.DEVICE, S.HIGH, 30, cooldown_s=120, action=A.FLAG),
    # ---- behaviour --------------------------------------------------------
    'av_desync':           _r(C.BEHAVIOR, S.HIGH, 24, cooldown_s=60, min_confidence=0.65,
                              action=A.FLAG, hint=_H_FEED),
    'second_voice':        _r(C.BEHAVIOR, S.HIGH, 18, cooldown_s=180, min_confidence=0.6, action=A.FLAG, hint=_H_PRESENCE),
    'latency_signature':   _r(C.BEHAVIOR, S.MEDIUM, 14, cooldown_s=180, min_confidence=0.6),
    # ---- connectivity -----------------------------------------------------
    'disconnected':        _r(C.CONNECTIVITY, S.LOW, 4, cooldown_s=30, min_confidence=0.0),
    'excessive_reconnects': _r(C.CONNECTIVITY, S.MEDIUM, 10, cooldown_s=300, min_confidence=0.0),
}

DEFAULT_CATEGORY_CAPS: dict[str, float] = {
    Category.IDENTITY.value: 100, Category.TAMPERING.value: 70, Category.PRESENCE.value: 50,
    Category.ENVIRONMENT.value: 45, Category.DEVICE.value: 40, Category.ATTENTION.value: 30,
    Category.BEHAVIOR.value: 35, Category.CONNECTIVITY.value: 15,
}

FRAME_DETECTORS = (
    'video_quality', 'face_presence', 'gaze', 'head_pose', 'reading_pattern', 'periodic_glance',
    'objects', 'identity', 'liveness', 'feed_integrity',
)
EVENT_DETECTORS = ('browser_telemetry', 'video_presence', 'screen_share', 'client_integrity', 'av_sync', 'second_voice',
                   'response_latency', 'connectivity')

#: accommodation -> detectors / rule kinds it switches off
ACCOMMODATIONS: dict[str, dict[str, tuple[str, ...]]] = {
    # candidates who cannot hold a typical gaze/posture (motor, vision, ADHD, ...)
    'relaxed_gaze': {'detectors': ('gaze', 'head_pose', 'reading_pattern', 'periodic_glance'),
                     'kinds': ('gaze_off_screen', 'head_turned_away', 'looking_down',
                               'reading_pattern', 'periodic_glance')},
    # screen-reader / assistive tooling legitimately uses clipboard & shortcuts
    'assistive_technology': {'detectors': (),
                             'kinds': ('clipboard_copy', 'clipboard_paste', 'blocked_shortcut',
                                       'remote_access_suspected', 'window_blur')},
    # needs to look at notes for medical / language reasons
    'reference_notes': {'detectors': ('reading_pattern', 'periodic_glance'),
                        'kinds': ('looking_down', 'reading_pattern', 'periodic_glance',
                                  'reference_material')},
    # bathroom breaks, caregivers in the room
    'shared_space': {'detectors': (),
                     'kinds': ('additional_person', 'face_missing', 'face_out_of_frame', 'second_voice')},
}


@dataclass(frozen=True)
class Policy:
    name: str
    rules: Mapping[str, Rule]
    category_caps: Mapping[str, float] = field(default_factory=lambda: dict(DEFAULT_CATEGORY_CAPS))
    # score half-life: how fast old incidents stop counting towards *live* actions
    half_life_s: float = 300.0
    # live-score thresholds
    warn_at: float = 20.0
    flag_at: float = 40.0
    terminate_at: float = 85.0            # ends the interview only when something was repeated after its warning, otherwise flags it
    # final verdict thresholds use the *undecayed* cumulative score
    review_at: float = 30.0
    fail_at: float = 85.0
    max_strikes: int = 3
    strikes_terminate: bool = True
    strike_gap_s: float = 20.0            # whatever is noticed this soon after a strike belongs to it: time to react to the warning
    grace_period_s: float = 8.0           # no soft scoring while camera/baseline settle
    calibration_s: float = 6.0            # seconds of clean frames to learn the candidate's neutral pose
    heartbeat_timeout_s: float = 30.0
    disconnect_grace_s: float = 90.0      # session may be resumed within this window
    max_reconnects: int = 6
    max_evidence_per_session: int = 60
    frame_rate_hz: float = 2.0            # target analysis rate (client is told this)
    require_identity_reference: bool = False
    require_screen_share: bool = False
    require_id: bool = False
    require_side_camera: bool = False
    min_video_coverage: float = 0.6       # below this a clean session is routed to a person
    allow_degraded_video: bool = False    # start even if this server cannot analyse video
    detectors: tuple[str, ...] = FRAME_DETECTORS + EVENT_DETECTORS
    detector_config: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    accommodations: tuple[str, ...] = ()

    # -- helpers -----------------------------------------------------------
    @property
    def wants_video(self) -> bool:
        return 'face_presence' in self.detectors

    def rule(self, kind: str) -> Rule | None:
        return self.rules.get(kind)

    def with_overrides(self, overrides: Mapping[str, Any] | None) -> 'Policy':
        """Apply a sparse dict of overrides (from the integrator's API call)."""
        if not overrides:
            return self
        allowed = {'warn_at', 'flag_at', 'terminate_at', 'review_at', 'fail_at', 'max_strikes',
                   'strikes_terminate', 'grace_period_s', 'calibration_s', 'heartbeat_timeout_s',
                   'disconnect_grace_s', 'max_reconnects', 'frame_rate_hz', 'half_life_s',
                   'require_identity_reference', 'require_screen_share', 'require_id', 'require_side_camera', 'min_video_coverage',
                   'allow_degraded_video', 'max_evidence_per_session'}
        kwargs = {k: v for k, v in overrides.items() if k in allowed}
        pol = replace(self, **kwargs)
        if 'detector_config' in overrides:
            merged = copy.deepcopy(dict(self.detector_config))
            for det, conf in overrides['detector_config'].items():
                merged.setdefault(det, {}).update(conf)
            pol = replace(pol, detector_config=merged)
        if 'disable_detectors' in overrides:
            off = set(overrides['disable_detectors'])
            pol = replace(pol, detectors=tuple(d for d in pol.detectors if d not in off))
        if 'rule_weights' in overrides:
            rules = dict(pol.rules)
            for kind, w in overrides['rule_weights'].items():
                if kind in rules:
                    rules[kind] = replace(rules[kind], weight=float(w))
            pol = replace(pol, rules=rules)
        if overrides.get('accommodations'):
            pol = pol.with_accommodations(overrides['accommodations'])
        return pol

    def with_accommodations(self, names) -> 'Policy':
        names = tuple(sorted(set(self.accommodations) | set(names)))
        unknown = [n for n in names if n not in ACCOMMODATIONS]
        if unknown:
            raise ValueError(f'Unknown accommodation(s): {unknown}')
        off_det, off_kind = set(), set()
        for n in names:
            off_det.update(ACCOMMODATIONS[n]['detectors'])
            off_kind.update(ACCOMMODATIONS[n]['kinds'])
        rules = {k: v for k, v in self.rules.items() if k not in off_kind}
        dets = tuple(d for d in self.detectors if d not in off_det)
        return replace(self, rules=rules, detectors=dets, accommodations=names)

    def to_dict(self) -> dict:
        return {
            'name': self.name, 'version': POLICY_VERSION,
            'half_life_s': self.half_life_s, 'warn_at': self.warn_at, 'flag_at': self.flag_at,
            'terminate_at': self.terminate_at, 'review_at': self.review_at, 'fail_at': self.fail_at,
            'max_strikes': self.max_strikes, 'strike_gap_s': self.strike_gap_s, 'strikes_terminate': self.strikes_terminate,
            'grace_period_s': self.grace_period_s, 'calibration_s': self.calibration_s,
            'heartbeat_timeout_s': self.heartbeat_timeout_s, 'disconnect_grace_s': self.disconnect_grace_s,
            'max_reconnects': self.max_reconnects, 'frame_rate_hz': self.frame_rate_hz,
            'require_identity_reference': self.require_identity_reference,
            'require_screen_share': self.require_screen_share, 'require_id': self.require_id,
            'require_side_camera': self.require_side_camera, 'min_video_coverage': self.min_video_coverage,
            'allow_degraded_video': self.allow_degraded_video,
            'detectors': list(self.detectors),
            'detector_config': {k: dict(v) for k, v in self.detector_config.items()},
            'accommodations': list(self.accommodations),
            'category_caps': dict(self.category_caps),
            'rules': {k: {'category': r.category.value, 'severity': int(r.severity), 'weight': r.weight,
                          'cooldown_s': r.cooldown_s, 'min_confidence': r.min_confidence,
                          'strike': r.strike, 'action': int(r.action)} for k, r in self.rules.items()},
        }

    def fingerprint(self) -> str:
        blob = json.dumps(self.to_dict(), sort_keys=True, separators=(',', ':'))
        return hashlib.sha256(blob.encode()).hexdigest()[:16]


def _scaled(rules: Mapping[str, Rule], scale: float, overrides: Mapping[str, dict] | None = None) -> dict[str, Rule]:
    out = {}
    for k, r in rules.items():
        kw = {'weight': round(r.weight * scale, 2), **(overrides or {}).get(k, {})}   # explicit override wins
        out[k] = replace(r, **kw)
    return out


def lenient() -> Policy:
    """Practice rounds, low-stakes screening, accessibility-first deployments."""
    overrides = {k: {'strike': False} for k, r in BASE_RULES.items() if r.strike}
    for k in ('identity_changed', 'multiple_faces', 'phone_detected', 'static_image_suspected',
              'feed_loop_suspected', 'virtual_camera'):
        overrides[k] = {'strike': True}
    return Policy(
        name='lenient', rules=_scaled(BASE_RULES, 0.6, overrides),
        warn_at=30, flag_at=55, terminate_at=100, review_at=40, fail_at=100,
        max_strikes=5, strikes_terminate=False, grace_period_s=30, half_life_s=240,
        detector_config={
            'face_presence': {'min_missing_s': 8.0, 'min_multi_s': 4.0},
            'gaze': {'min_duration_s': 5.0, 'wander_share': 0.6}, 'head_pose': {'min_duration_s': 5.0},
            'objects': {'min_hits': 3, 'window': 5},
        },
    )


def standard() -> Policy:
    """Default for hiring screens."""
    return Policy(
        name='standard', rules=dict(BASE_RULES),
        detector_config={
            'face_presence': {'min_missing_s': 3.0, 'min_multi_s': 2.0},
            'gaze': {'min_duration_s': 2.5}, 'head_pose': {'min_duration_s': 2.5},
        },
    )


def strict() -> Policy:
    """Certification / high-stakes hiring: lower tolerance, faster escalation."""
    overrides = {
        'virtual_camera': {'action': A.TERMINATE},
        'identity_changed': {'action': A.TERMINATE},
        'feed_loop_suspected': {'action': A.TERMINATE},
        'multiple_faces': {'weight': 36.0},
        'phone_detected': {'weight': 34.0},
        'window_blur': {'strike': True},
        'clipboard_paste': {'strike': True},
    }
    return Policy(
        name='strict', rules=_scaled(BASE_RULES, 1.25, overrides),
        warn_at=15, flag_at=30, terminate_at=70, review_at=20, fail_at=70,
        max_strikes=2, grace_period_s=6, half_life_s=420,
        require_identity_reference=False,
        detector_config={
            'face_presence': {'min_missing_s': 2.5, 'min_multi_s': 1.5},
            'gaze': {'min_duration_s': 1.8, 'wander_share': 0.33}, 'head_pose': {'min_duration_s': 1.8},
        },
    )


def practice() -> Policy:
    """For students: they see the same warnings as in a real interview, but nothing ends it and nobody else sees it. No biometrics."""
    base = standard()
    off = {'identity', 'liveness', 'second_voice', 'latency_signature'}
    return replace(base, name='practice', rules={k: replace(r, strike=False, action=Action.NONE) for k, r in base.rules.items()},
                   detectors=tuple(d for d in base.detectors if d not in off),
                   warn_at=101, flag_at=101, terminate_at=101, review_at=1e9, fail_at=1e9, strikes_terminate=False,
                   min_video_coverage=0.0, allow_degraded_video=True)


_FLAGS = {'strikes_terminate', 'require_identity_reference', 'require_screen_share', 'require_id', 'require_side_camera', 'allow_degraded_video'}
_RANGES = {'warn_at': (1, 1000), 'flag_at': (1, 1000), 'terminate_at': (1, 1000), 'review_at': (1, 1000), 'fail_at': (1, 1000), 'max_strikes': (1, 100),
           'grace_period_s': (0, 600), 'calibration_s': (1, 120), 'heartbeat_timeout_s': (10, 600), 'disconnect_grace_s': (10, 3600), 'max_reconnects': (0, 1000),
           'frame_rate_hz': (0.5, 5), 'half_life_s': (5, 7200), 'min_video_coverage': (0, 1), 'max_evidence_per_session': (0, 200)}
_WHOLE = {'max_strikes', 'max_reconnects', 'max_evidence_per_session'}


def _number(name: str, v: Any, low: float, high: float, whole: bool = False) -> None:
    if isinstance(v, bool) or not isinstance(v, int if whole else (int, float)) or not low <= v <= high:
        raise ValueError(f'{name} must be a {"whole number" if whole else "number"} from {low} to {high}')


def check_overrides(overrides: Mapping[str, Any]) -> None:
    """Overrides come from other people's software. Whatever is stored here is used again and again by sockets and jobs, so nothing of a wrong
    type or size gets in. Raises ``ValueError`` with a message for the caller."""
    from .detector_base import registered
    known = registered()
    if len(json.dumps(overrides, default=str)) > 20_000:
        raise ValueError('policy_overrides is too large')
    for name, v in overrides.items():
        if name in _FLAGS:
            if not isinstance(v, bool):
                raise ValueError(f'{name} must be true or false')
        elif name in _RANGES:
            _number(name, v, *_RANGES[name], whole=name in _WHOLE)
        elif name == 'disable_detectors':
            if not isinstance(v, list) or not all(isinstance(d, str) and d in known for d in v):
                raise ValueError(f'disable_detectors must be a list of names from {sorted(known)}')
        elif name == 'rule_weights':
            if not isinstance(v, dict) or not set(v) <= set(BASE_RULES):
                raise ValueError('rule_weights must map known signals to numbers')
            for kind, w in v.items():
                _number(f'rule_weights.{kind}', w, 0, 100)
        elif name == 'detector_config':
            if not isinstance(v, dict) or not all(d in known and isinstance(c, dict) and len(c) <= 20 for d, c in v.items()):
                raise ValueError(f'detector_config must map detectors to their settings; detectors are {sorted(known)}')
            for d, conf in v.items():
                for key, value in conf.items():
                    if not isinstance(value, bool):
                        _number(f'detector_config.{str(d)[:40]}.{str(key)[:40]}', value, 0, 120)
        elif name == 'accommodations':
            # they switch checks off, so they come in their own field, where they are validated, stored and shown in the report
            raise ValueError('accommodations are not a policy override; send them as `accommodations`')
        else:
            raise ValueError(f'Unknown override {str(name)[:60]!r}')


#: chosen by the platform, not offered to companies
INTERNAL = {'practice': practice}
PRESETS = {'lenient': lenient, 'standard': standard, 'strict': strict}


def get_policy(name: str = 'standard', overrides: Mapping[str, Any] | None = None) -> Policy:
    try:
        base = {**PRESETS, **INTERNAL}[name]()
    except KeyError:
        raise ValueError(f'Unknown policy preset {name!r}; choose from {sorted(PRESETS)}')
    return base.with_overrides(overrides)
