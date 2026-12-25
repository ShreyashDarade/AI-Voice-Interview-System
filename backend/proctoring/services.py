"""
Proctoring service layer -- the only place that mutates sessions.

All state changes run inside ``transaction.atomic`` with the session row locked,
and the risk engine is rebuilt from persisted events every time, so correctness
does not depend on which worker/process handled the request.

Who owns the live socket is also a database fact (``ProctorSession.owner_conn``).
A socket that was replaced, on this process or another one, can no longer pause
the session, and every socket learns about a change of state from ``heartbeat``
or ``poll`` even if the push through the channel layer never arrives.
"""
from __future__ import annotations

import hashlib
from functools import cache
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone as dt_tz
from typing import Iterable, Mapping

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from core.models import Interview, Recording, Resume, Scorecard

from . import session_push, webhooks
from .framework import audit_chain, session_tokens
from .framework.policy import POLICY_VERSION, Policy, check_overrides, get_policy
from .framework.pipeline import Pipeline
from .framework.risk_engine import CountedEvent, RiskEngine
from .framework.signal_types import Category, Severity, Action, Decision, Signal, Verdict
from .models import Evidence, ProctorEvent, ProctorSession, Tenant

logger = logging.getLogger(__name__)

LIMITATIONS = [
    'Signals are evidence for review, not proof of misconduct.',
    'Browser telemetry is reported by the candidate\'s device and can be forged; it is only corroboration.',
    'Gaze and head-pose estimates come from a webcam and have limited accuracy (roughly +/-10 degrees).',
    'Overlay tools that hide from screen capture, and a second device out of camera view, cannot be '
    'detected from video alone.',
]


# A dropped connection has the policy's 90 s. Whoever has opened the page again gets three minutes more, never over a quarter of an hour in all.
COMING_BACK_S, LONGEST_BREAK_S, MAX_HOLD_S = 180, 900, 1800


class ProctorError(Exception):
    """Business-rule violation; ``code`` is machine readable."""

    def __init__(self, code: str, message: str = '', http_status: int = 409):
        super().__init__(message or code)
        self.code, self.http_status = code, http_status


@dataclass
class ApplyResult:
    decision: Decision | None
    persisted: list[ProctorEvent] = field(default_factory=list)
    state: str = ''
    terminated: bool = False


@dataclass
class SocketStatus:
    """What the database says about a socket: ``ok``, ``replaced`` by a newer one, or ``ended``."""
    status: str
    session: ProctorSession
    issues: list[dict] = field(default_factory=list)


# --------------------------------------------------------------------------- helpers
def policy_for(s: ProctorSession) -> Policy:
    overrides = dict(s.policy_overrides or {})
    overrides.pop('accommodations', None)          # agreed adjustments are a field of their own; rows from before that rule may still hold them here
    if s.accommodations:
        overrides['accommodations'] = list(s.accommodations)
    p = get_policy(s.policy_name, overrides)
    if s.policy_fingerprint and p.fingerprint() != s.policy_fingerprint:
        logger.warning('Policy drift for session %s (stored %s, now %s)', s.id, s.policy_fingerprint, p.fingerprint())
    return p


def engine_for(s: ProctorSession, policy: Policy) -> RiskEngine:
    eng = RiskEngine(policy, started_at=s.started_at.timestamp() if s.started_at else None,
                     floor=Action(s.max_action))
    rows = s.events.filter(counted=True).order_by('seq').values_list(
        'kind', 'category', 'severity', 'points', 'ts', 'strike', 'confidence', 'id')
    from .framework.signal_types import Category, Severity
    eng.replay(CountedEvent(kind=k, category=Category(c), severity=Severity(sev), points=pts, ts=ts,
                            strike=st, confidence=cf, event_id=str(i))
               for k, c, sev, pts, ts, st, cf, i in rows)
    return eng


def _lock(session_id) -> ProctorSession:
    try:
        return ProctorSession.objects.select_for_update(of=('self',)).select_related('tenant', 'interview').get(
            pk=session_id)
    except ProctorSession.DoesNotExist:
        raise ProctorError('session_not_found', 'Session not found', 404)


def append_event(s: ProctorSession, *, kind: str, source: str = 'system', category: str = '', severity: int = 0,
                 confidence: float = 0.0, points: float = 0.0, strike: bool = False, counted: bool = False,
                 action: int | None = None, details: Mapping | None = None, evidence_sha256: str = '',
                 ts: float | None = None) -> ProctorEvent:
    """Caller must hold the session lock and save ``s`` afterwards (we update seq/head in memory)."""
    ev = ProctorEvent(session=s, seq=s.event_seq + 1, ts=ts if ts is not None else time.time(), source=source,
                      kind=kind, category=category, severity=severity, confidence=confidence, points=points,
                      strike=strike, counted=counted, action=s.max_action if action is None else action,
                      details=audit_chain.plain(dict(details or {})), evidence_sha256=evidence_sha256, prev_hash=s.chain_head)
    ev.hash = audit_chain.link(ev.prev_hash, ev.chain_body())
    ev.save()
    s.event_seq, s.chain_head = ev.seq, ev.hash
    return ev


def _wipe_biometrics(s: ProctorSession) -> None:
    s.reference_embedding = None
    ds = dict(s.detector_state or {})
    ds.pop('identity', None)
    s.detector_state = ds


def prepare_evidence_jpeg(jpeg: bytes, max_width: int = 640, quality: int = 70) -> bytes:
    import cv2
    from .vision.image_decoding import BadFrame, decode_checked
    try:
        img = decode_checked(jpeg)
    except BadFrame:
        return b''                                 # the observation counts without its picture
    if img.shape[1] > max_width:
        img = cv2.resize(img, (max_width, max(1, int(img.shape[0] * max_width / img.shape[1]))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return buf.tobytes() if ok else b''


# --------------------------------------------------------------------------- creation
@transaction.atomic
def create_session(*, interview: Interview, tenant: Tenant, policy_name: str | None = None,
                   overrides: Mapping | None = None, accommodations: Iterable[str] = (), external_ref: str = '',
                   reference_embedding=None) -> ProctorSession:
    policy_name = policy_name or tenant.default_policy or settings.PROCTOR['DEFAULT_POLICY']
    overrides = dict(overrides or {})
    accommodations = sorted(set(accommodations))
    try:
        check_overrides(overrides)
        policy = get_policy(policy_name, {**overrides, 'accommodations': accommodations})
        Pipeline(policy)                          # a setting no detector can work with is refused here, not when the candidate connects
    except (ValueError, TypeError) as exc:
        raise ProctorError('invalid_policy', str(exc), 400)
    cfg = settings.PROCTOR
    days = tenant.evidence_retention_days or cfg['SESSION_RETENTION_DAYS']
    s = ProctorSession.objects.create(
        tenant=tenant, interview=interview, external_ref=external_ref[:128], policy_name=policy_name,
        policy_overrides=overrides, accommodations=accommodations, policy_fingerprint=policy.fingerprint(),
        policy_version=POLICY_VERSION, reference_embedding=reference_embedding,
        retention_until=timezone.now() + timedelta(days=days))
    append_event(s, kind='session_created', details={'policy': policy_name, 'policy_fingerprint': s.policy_fingerprint,
                                                     'accommodations': accommodations,
                                                     'reference_provided': reference_embedding is not None})
    s.save()
    webhooks.enqueue(s, 'session.created')
    return s


def issue_side_camera_token(s: ProctorSession) -> str:
    cfg = settings.PROCTOR
    return session_tokens.issue(cfg['TOKEN_SECRET'], str(s.id), 'side_camera', cfg['TOKEN_TTL_S'])


def issue_credentials(s: ProctorSession) -> dict:
    cfg = settings.PROCTOR
    policy = policy_for(s)
    token = session_tokens.issue(cfg['TOKEN_SECRET'], str(s.id), 'candidate', cfg['TOKEN_TTL_S'])
    return {
        'candidate_token': token,
        'telemetry_key': session_tokens.derive_session_key(cfg['TOKEN_SECRET'], str(s.id)),
        'expires_in': cfg['TOKEN_TTL_S'],
        'frame_rate_hz': policy.frame_rate_hz,
        'max_frame_bytes': cfg['MAX_FRAME_BYTES'],
        'ws_path': f'/ws/proctor/{s.id}/',
    }


# --------------------------------------------------------------------------- lifecycle
@transaction.atomic
def record_consent(session_id, *, ip: str | None) -> ProctorSession:
    s = _lock(session_id)
    if s.is_terminal:
        raise ProctorError('session_ended', 'Session already ended')
    if s.consent_at:
        return s                                   # the first agreement is the record; saying it again changes nothing
    s.consent_at, s.consent_ip = timezone.now(), ip
    s.consent_version = settings.PROCTOR['CONSENT_VERSION']            # what this server showed, never what a browser claims
    if s.state == ProctorSession.State.CREATED:
        s.state = ProctorSession.State.PREFLIGHT
    append_event(s, kind='consent_recorded', details={'version': s.consent_version})
    s.save()
    return s


@transaction.atomic
def record_preflight(session_id, result: Mapping) -> ProctorSession:
    s = _lock(session_id)
    if s.is_terminal:
        raise ProctorError('session_ended', 'Session already ended')         # the log of a finished session is closed
    append_event(s, kind='preflight', details={'ready': result.get('ready'), 'issues': result.get('issues', [])})
    s.save()
    return s


@transaction.atomic
def record_id_check(session_id, result: Mapping) -> ProctorSession:
    """Keeps the outcome only; the picture of the document is never stored."""
    s = _lock(session_id)
    if s.is_terminal or s.started_at:
        raise ProctorError('too_late', 'The ID check happens before the interview')
    if not s.consent_at:
        raise ProctorError('consent_required', 'Agree to the interview first', 412)
    s.id_check = {k: result.get(k) for k in ('face_match', 'name_match', 'readable', 'problems')}
    if result.get('face_match') and result.get('live_embedding'):
        s.reference_embedding = result['live_embedding']     # whoever showed the document has to be the one who sits the interview
    append_event(s, kind='id_checked', details=s.id_check)
    s.save()
    return s


def side_camera_wanted(session_id) -> bool:
    """Only interviews that ask for a second camera take pictures from one, and only while they are open."""
    s = ProctorSession.objects.filter(pk=session_id).exclude(state__in=ProctorSession.TERMINAL).first()
    return s is not None and policy_for(s).require_side_camera


def side_camera_seen(session_id) -> bool:
    """Heartbeat of the phone. False when the session is over."""
    return bool(ProctorSession.objects.filter(pk=session_id).exclude(state__in=ProctorSession.TERMINAL).update(side_camera_at=timezone.now()))


def _keep_to_time(s: ProctorSession) -> None:
    """An interview with a fixed time starts then, by this server's clock, and not long after."""
    plan = s.interview.plan or {}
    if s.interview.status != Interview.Status.PENDING or not plan.get('starts_at'):
        return
    now = timezone.now()
    if now < datetime.fromisoformat(plan['starts_at']):
        raise ProctorError('too_early', 'The interview has not begun yet. It starts at the agreed time.')
    if now > datetime.fromisoformat(plan['start_by']):
        raise ProctorError('too_late', 'The time for this interview has passed. Ask the hiring team for a new one.', 410)


@transaction.atomic
def start_session(session_id, *, ip: str | None, user_agent: str = '') -> ProctorSession:
    s = _lock(session_id)
    if s.is_terminal:
        raise ProctorError('session_ended', 'Session already ended')
    if s.started_at:
        # Coming back after a break is the socket's job (_resume): it records the gap and leaves the start and its grace period alone.
        return s
    if not s.consent_at:
        raise ProctorError('consent_required', 'Candidate consent is required before starting', 412)
    _keep_to_time(s)
    policy = policy_for(s)
    if policy.require_identity_reference and s.reference_embedding is None:
        raise ProctorError('reference_required', 'This policy requires a reference photo', 412)
    if policy.require_id and s.id_check is None:
        raise ProctorError('id_required', 'Show an identity document first', 412)
    if policy.wants_video and not policy.allow_degraded_video:
        from .session_runtime import capabilities
        if not capabilities()['video']:
            # Failing closed: an interview nobody can proctor must not start looking like a proctored one.
            raise ProctorError('proctoring_unavailable', 'Video analysis is not available on this server', 503)
    if s.interview.status == Interview.Status.PENDING:
        from hiring.services import keep_daily_limit             # several people can have agreed while there was room for one
        keep_daily_limit(s.tenant, s.interview.duration_minutes, exclude=s.interview_id)
    now = timezone.now()
    s.state, s.started_at = ProctorSession.State.ACTIVE, now
    s.first_ip = s.last_ip = ip
    s.ua_hash = hashlib.sha256(user_agent.encode()).hexdigest()
    s.last_heartbeat = now
    if s.interview.status == Interview.Status.PENDING:
        s.interview.start()
    append_event(s, kind='session_started', details={})
    s.save()
    webhooks.enqueue(s, 'session.started')
    return s


@transaction.atomic
def attach_connection(session_id, conn_id: str, *, ip: str | None, user_agent: str = '') -> tuple[ProctorSession, float, list[dict]]:
    """Make ``conn_id`` the owner of the session. Returns (session, gap in seconds, transport issues)."""
    s = _lock(session_id)
    if s.is_terminal:
        raise ProctorError('session_ended', 'Session already ended')
    issues: list[dict] = []
    ua_hash = hashlib.sha256(user_agent.encode()).hexdigest() if user_agent else ''
    if s.owner_conn and s.state == ProctorSession.State.ACTIVE and ua_hash and s.ua_hash and ua_hash != s.ua_hash:
        # Still connected elsewhere, from a different browser. A page reload keeps the same one and is not evidence.
        issues.append({'issue': 'concurrent_session'})
    if ip and s.started_at and s.last_ip and ip != s.last_ip:
        issues.append({'issue': 'ip_changed', 'from': s.last_ip, 'to': ip})
    replaced = bool(s.owner_conn)
    s.owner_conn = conn_id
    if s.state == ProctorSession.State.ACTIVE:
        _release_hold(s)                           # let in before the sweep had noticed that nobody was there
    gap = _resume(s)
    s.last_heartbeat = timezone.now()
    s.last_ip = ip or s.last_ip
    s.save()
    if replaced:
        session_push.push(s.id, 'replaced', owner=conn_id)
    return s, gap, issues


def _resume(s: ProctorSession) -> float:
    if s.state != ProctorSession.State.PAUSED or not s.disconnected_at:
        return 0.0
    gap = (timezone.now() - s.disconnected_at).total_seconds()
    # Only what was our fault is forgiven. Somebody who left by themselves, and then found no place, is still counted for the time before that.
    own = min(gap, max(0.0, (s.hold_since - s.disconnected_at).total_seconds())) if s.hold_since else gap
    if s.hold_since and own <= 10:
        own = 0.0                                  # the connection broke and the next one was turned away: one event, and ours
    ours = _release_hold(s)
    s.reconnect_count += bool(own) or not ours
    s.state, s.disconnected_at, s.grace_until = ProctorSession.State.ACTIVE, None, None
    append_event(s, kind='connection_restored', details={'gap_s': round(gap, 1), 'reconnects': s.reconnect_count, **({'platform_fault_s': ours} if ours else {})})
    return own


def _release_hold(s: ProctorSession) -> int:
    if s.hold_since is None:
        return 0
    lost = min(MAX_HOLD_S - s.held_s, int((timezone.now() - s.hold_since).total_seconds()))
    s.held_s, s.hold_since = s.held_s + max(0, lost), None
    return max(1, lost)


@transaction.atomic
def hold(session_id, *, turned_away: bool = False) -> None:
    """The interview cannot go on because of us: every place is taken, or the interviewer does not answer. It waits, and the time is given back.

    ``turned_away``: a connection was refused. While another one is running the interview, nothing is being lost."""
    s = _lock(session_id)
    if s.is_terminal or not s.started_at or s.held_s >= MAX_HOLD_S:
        return
    if turned_away and s.owner_conn and s.state == ProctorSession.State.ACTIVE:
        return
    now = timezone.now()
    s.hold_since = s.hold_since or now
    s.grace_until = s.hold_since + timedelta(seconds=MAX_HOLD_S - s.held_s)
    s.save(update_fields=['hold_since', 'grace_until', 'updated_at'])


@transaction.atomic
def coming_back(session_id) -> None:
    """The candidate has opened the page again and has to look at the camera check first, so a little more time than for a dropped connection."""
    s = _lock(session_id)
    if s.state != ProctorSession.State.PAUSED or not s.disconnected_at:
        return
    until = min(timezone.now() + timedelta(seconds=COMING_BACK_S), s.disconnected_at + timedelta(seconds=LONGEST_BREAK_S))
    if s.grace_until is None or until > s.grace_until:
        s.grace_until = until
        s.save(update_fields=['grace_until', 'updated_at'])


@transaction.atomic
def note(session_id, kind: str, details: Mapping | None = None) -> None:
    """Something the reviewer should know that counts against nobody."""
    s = _lock(session_id)
    if not s.is_terminal:
        append_event(s, kind=kind, details=details)
        s.save()


@transaction.atomic
def heartbeat(session_id, conn_id: str, *, ip: str | None, user_agent: str = '') -> SocketStatus:
    """Record a sign of life from the candidate's browser. A session paused for silence resumes here."""
    s = _lock(session_id)
    if s.is_terminal:
        return SocketStatus('ended', s)
    if s.owner_conn != conn_id:
        return SocketStatus('replaced', s)
    issues: list[dict] = []
    ua_hash = hashlib.sha256(user_agent.encode()).hexdigest() if user_agent else s.ua_hash
    if s.ua_hash and ua_hash != s.ua_hash:
        issues.append({'issue': 'ua_changed'})
        s.ua_hash = ua_hash
    if ip and s.last_ip and ip != s.last_ip:
        issues.append({'issue': 'ip_changed', 'from': s.last_ip, 'to': ip})
    if ip:
        s.last_ip = ip
    _resume(s)
    if s.hold_since and (timezone.now() - s.hold_since).total_seconds() > 20:
        s.hold_since = s.grace_until = None        # the interview is running, so nothing was lost and nothing is given back
    s.last_heartbeat = timezone.now()
    s.save()
    return SocketStatus('ok', s, issues)


def poll(session_id, conn_id: str) -> SocketStatus | None:
    """Lock-free check used between heartbeats. None when the session was erased."""
    s = ProctorSession.objects.select_related('interview').filter(pk=session_id).first()
    if s is None:
        return None
    return SocketStatus('ended' if s.is_terminal else 'ok' if s.owner_conn == conn_id else 'replaced', s)


def _pause(s: ProctorSession, kind: str) -> None:
    s.state, s.disconnected_at = ProctorSession.State.PAUSED, timezone.now()
    append_event(s, kind=kind)
    s.save()


@transaction.atomic
def connection_lost(session_id, conn_id: str) -> None:
    """The owning socket closed. A socket that was already replaced must not pause its successor's session."""
    s = _lock(session_id)
    if s.owner_conn != conn_id:
        return
    s.owner_conn = ''
    if s.state == ProctorSession.State.ACTIVE:
        _pause(s, 'connection_lost')
    else:
        s.save(update_fields=['owner_conn', 'updated_at'])


def _coverage(s: ProctorSession, policy: Policy, now: datetime) -> float | None:
    """Share of the time in which the candidate was seen. None when the policy does not use video.

    Time and not frames: a busy server skips frames, which must not count against the candidate, and a browser that sends more of
    them must not make up for minutes without a picture."""
    if not policy.wants_video or not s.started_at:
        return None
    elapsed = (now - s.started_at).total_seconds() - s.held_s
    return min(1.0, s.seen_seconds / elapsed) if elapsed > 0 else None


_INTERVIEW_STATUS = {ProctorSession.State.COMPLETED: Interview.Status.COMPLETED,
                     ProctorSession.State.TERMINATED: Interview.Status.TERMINATED,
                     ProctorSession.State.EXPIRED: Interview.Status.EXPIRED}


def _finish(s: ProctorSession, state: str, verdict: Verdict, reason: str, event_kind: str, webhook: str) -> None:
    now = timezone.now()
    policy = policy_for(s)
    s.video_coverage = _coverage(s, policy, now)
    if verdict == Verdict.CLEAR and s.video_coverage is not None and s.video_coverage < policy.min_video_coverage:
        # "Nothing suspicious" means nothing when we barely saw the candidate.
        verdict = Verdict.REVIEW
        append_event(s, kind='low_video_coverage', details={'coverage': round(s.video_coverage, 3),
                                                            'required': policy.min_video_coverage})
    if verdict == Verdict.CLEAR and s.id_check and not (s.id_check.get('face_match') and s.id_check.get('name_match')):
        verdict = Verdict.REVIEW              # a person has to look at the document mismatch
    s.state, s.verdict, s.ended_at, s.termination_reason = state, verdict.value, now, reason[:255]
    s.owner_conn = ''
    _wipe_biometrics(s)
    s.interview.finish(_INTERVIEW_STATUS[state], reason)
    if (s.interview.plan or {}).get('competencies'):
        Scorecard.objects.get_or_create(interview=s.interview)             # "being scored" from this moment on
    append_event(s, kind=event_kind, details={'reason': reason, 'verdict': verdict.value})
    s.save()
    webhooks.enqueue(s, webhook)
    from hiring.tasks import finish_interview
    finish_interview.configure(schedule_in={'seconds': 5}, queueing_lock=f'finish:{s.interview_id}').defer(
        interview_id=str(s.interview_id))
    session_push.push(s.id, 'ended', state=state)


@transaction.atomic
def complete_session(session_id, reason: str = 'candidate_completed') -> ProctorSession:
    s = _lock(session_id)
    if s.is_terminal:
        return s
    if not s.started_at:
        raise ProctorError('not_started', 'This interview has not started yet')
    eng = engine_for(s, policy_for(s))
    s.cumulative_score = eng.cumulative_score()
    verdict = eng.verdict()
    if verdict == Verdict.FAIL:      # floor already terminate-level
        verdict = Verdict.REVIEW
    _finish(s, ProctorSession.State.COMPLETED, verdict, reason, 'session_completed', 'session.completed')
    return s


@transaction.atomic
def terminate_session(session_id, reason: str, *, by: str = 'integrator') -> ProctorSession:
    """Ended by a person or their software. That says nothing about the candidate, so the verdict is what was observed until now."""
    s = _lock(session_id)
    if s.is_terminal:
        return s
    eng = engine_for(s, policy_for(s))
    s.cumulative_score = eng.cumulative_score()
    verdict = eng.verdict() if s.started_at else Verdict.REVIEW
    _finish(s, ProctorSession.State.TERMINATED, verdict, f'{by}: {reason}', 'session_terminated',
            'session.terminated')
    return s


def expire_stale(now: datetime | None = None) -> dict:
    """Pause sessions whose browser went silent, then expire the ones that never came back."""
    now = now or timezone.now()
    stats = {'paused': 0, 'expired': 0, 'overdue': 0}
    State, waited = ProctorSession.State, now - timedelta(seconds=5)
    for what, step, rows in (('paused', _pause_if_silent, ProctorSession.objects.filter(state=State.ACTIVE, last_heartbeat__lt=waited)),
                             ('expired', _expire_if_gone, ProctorSession.objects.filter(state=State.PAUSED, disconnected_at__lt=waited)),
                             ('overdue', _end_if_overdue, ProctorSession.objects.filter(state=State.ACTIVE, started_at__lt=now - timedelta(minutes=30)))):
        for sid in rows.values_list('id', flat=True):
            try:
                with transaction.atomic():
                    stats[what] += step(_lock(sid), now)
            except Exception:                      # noqa: BLE001 - one broken session must not keep all the others open
                logger.exception('session %s could not be checked', sid)
    return stats


def _end_if_overdue(s: ProctorSession, now: datetime) -> bool:
    """The interview's own connection keeps the time. This is for a session that is kept open in any other way: it would hold a place, and minutes of the daily limit."""
    if s.state != ProctorSession.State.ACTIVE or not s.started_at:
        return False
    limit = timedelta(minutes=s.interview.duration_minutes + settings.INTERVIEW_HARD_LIMIT_EXTRA_MINUTES + 15, seconds=s.held_s)
    if now - s.started_at <= limit:
        return False
    complete_session(s.pk, 'time_limit')
    return True


def _pause_if_silent(s: ProctorSession, now: datetime) -> bool:
    if s.state != ProctorSession.State.ACTIVE or (now - s.last_heartbeat).total_seconds() <= policy_for(s).heartbeat_timeout_s:
        return False
    _pause(s, 'heartbeat_lost')
    return True


def _expire_if_gone(s: ProctorSession, now: datetime) -> bool:
    if s.state != ProctorSession.State.PAUSED or (s.grace_until and now <= s.grace_until) or (now - s.disconnected_at).total_seconds() <= policy_for(s).disconnect_grace_s:
        return False
    # Abandonment is not proof of cheating: always route to a human, never auto-fail.
    _finish(s, ProctorSession.State.EXPIRED, Verdict.REVIEW, 'candidate_disconnected', 'session_expired', 'session.expired')
    return True


# --------------------------------------------------------------------------- signals
def _evidence_allowed(s: ProctorSession, policy: Policy, kind: str, strong: bool) -> bool:
    """Small things, which a candidate can cause at will, may use half of the pictures and a tenth per kind. The rest waits for what matters."""
    limit, used = policy.max_evidence_per_session, s.evidence.count()
    if strong:
        return used < limit
    return used < limit // 2 and s.evidence.filter(event__kind=kind).count() < max(2, limit // 10)


def apply_signals(session_id, signals: Iterable[Signal], *, jpeg: bytes | None = None, screen: bytes | None = None,
                  side: bytes | None = None, now: float | None = None) -> ApplyResult:
    """Persist what counts and return the resulting decision."""
    signals = list(signals)
    return _apply(session_id, signals, [('camera', jpeg), ('screen', screen), ('side', side)], now if now is not None else time.time())


@transaction.atomic
def _apply(session_id, signals: list[Signal], pictures: list[tuple[str, bytes | None]], now: float) -> ApplyResult:
    @cache
    def stills() -> list[tuple[str, bytes]]:
        """Made only when something counts; a condition that lasts reports itself with every frame."""
        return [(src, data) for src, raw in pictures if raw and (data := prepare_evidence_jpeg(raw, 640 if src == 'camera' else 1280))]

    s = _lock(session_id)
    # Nothing counts before the candidate has consented and started (pre-flight frames only calibrate).
    if s.is_terminal or s.state in (ProctorSession.State.CREATED, ProctorSession.State.PREFLIGHT):
        return ApplyResult(None, state=s.state, terminated=s.state == ProctorSession.State.TERMINATED)
    policy = policy_for(s)
    eng = engine_for(s, policy)
    persisted: list[ProctorEvent] = []
    decision: Decision | None = None
    prev_floor = eng.floor
    written: list[Evidence] = []

    try:
        decision = _count(s, signals, eng, policy, stills, persisted, written)
    except BaseException:
        for item in written:                       # the rows are undone with the transaction, the files are not
            item.file.delete(save=False)
        raise

    if decision is None:
        return ApplyResult(None, state=s.state)

    s.risk_score, s.cumulative_score = decision.score, eng.cumulative_score()
    s.strikes, s.max_action = decision.strikes, int(eng.floor)
    s.verdict = eng.verdict().value
    terminated = decision.action >= Action.TERMINATE
    if terminated:
        reasons = ', '.join(r['kind'] for r in decision.reasons[:3])
        _finish(s, ProctorSession.State.TERMINATED, Verdict.FAIL, f'policy: {reasons}', 'session_terminated',
                'session.terminated')
    else:
        if eng.floor >= Action.FLAG and prev_floor < Action.FLAG:
            webhooks.enqueue(s, 'session.flagged', {'reasons': decision.reasons[:3]})
        s.save()
    return ApplyResult(decision, persisted, s.state, terminated)


def _count(s: ProctorSession, signals: list[Signal], eng: RiskEngine, policy: Policy, stills, persisted: list, written: list) -> Decision | None:
    decision: Decision | None = None
    for sig in signals:
        ev = eng.ingest(sig)
        if ev is None:
            continue
        decision = eng.evaluate(sig.ts)
        # everything that is held against somebody comes with a picture, whether the camera or the browser noticed it
        keep = stills() if ((sig.capture_evidence or ev.category != Category.CONNECTIVITY)
                           and _evidence_allowed(s, policy, sig.kind, ev.strike or ev.severity >= Severity.HIGH)) else []
        digests = [hashlib.sha256(data).hexdigest() for _, data in keep]
        row = append_event(s, kind=sig.kind, source=sig.source.value, category=ev.category.value,
                           severity=int(ev.severity), confidence=ev.confidence, points=ev.points,
                           strike=ev.strike, counted=True, action=int(decision.action),
                           details={**sig.details, **{f'{src}_sha256': d for (src, _), d in zip(keep[1:], digests[1:])}},
                           evidence_sha256=digests[0] if digests else '', ts=sig.ts)
        for (src, data), digest in zip(keep, digests):
            item = Evidence(session=s, event=row, source=src, sha256=digest, size=len(data),
                            expires_at=timezone.now() + timedelta(days=settings.PROCTOR['EVIDENCE_RETENTION_DAYS']))
            item.file.save(f'{row.seq:05d}_{sig.kind}_{src}.jpg', ContentFile(data), save=False)
            written.append(item)
            item.save()
        persisted.append(row)
        if decision.action >= Action.TERMINATE:
            break
    return decision


@transaction.atomic
def save_runtime_state(session_id, state: Mapping, analyzed: int = 0, dropped: int = 0, seen: int = 0) -> None:
    """``analyzed``/``dropped``/``seen`` (seconds) are increments since the last save, so counts survive reconnects and restarts."""
    s = ProctorSession.objects.select_for_update().filter(pk=session_id).first()
    if not s or s.is_terminal:
        return
    s.baseline = state.get('baseline', {})
    s.detector_state = {**(s.detector_state or {}), **state.get('detectors', {})}
    s.frames_analyzed, s.frames_dropped = F('frames_analyzed') + analyzed, F('frames_dropped') + dropped
    s.seen_seconds = F('seen_seconds') + (seen if s.started_at else 0)              # the camera check does not count
    s.save(update_fields=['baseline', 'detector_state', 'frames_analyzed', 'frames_dropped', 'seen_seconds', 'updated_at'])


@transaction.atomic
def accept_telemetry_seq(session_id, seq: int) -> tuple[bool, int]:
    """Enforce strictly increasing batch sequence numbers. Returns (accepted, expected_next)."""
    s = _lock(session_id)
    if seq <= s.telemetry_seq:
        return False, s.telemetry_seq + 1
    s.telemetry_seq = seq
    s.save(update_fields=['telemetry_seq'])
    return True, seq + 1


# --------------------------------------------------------------------------- reporting
def _attention(s: ProctorSession) -> dict | None:
    """Where the candidate looked, as shares of the time we could see their eyes."""
    t = (s.detector_state or {}).get('gaze') or {}
    total = sum(t.get(k, 0) for k in ('screen', 'away', 'down'))
    if total < 5:
        return None
    return {'screen': round(t['screen'] / total, 3), 'away': round(t['away'] / total, 3), 'down': round(t['down'] / total, 3),
            'longest_away_s': t.get('longest_away', 0), 'looks_away': int(t.get('looks_away', 0)), 'seconds': round(total)}


def candidate_view(s: ProctorSession) -> dict:
    p = policy_for(s)
    return {'session_id': str(s.id), 'state': s.state, 'strikes': s.strikes, 'max_strikes': p.max_strikes,
            'warning_level': int(Action(s.max_action)) if s.max_action < int(Action.TERMINATE) else 4,
            'frame_rate_hz': p.frame_rate_hz, 'require_screen_share': p.require_screen_share}


def verify_chain(s: ProctorSession) -> tuple[bool, int | None]:
    recs = ({'prev_hash': e.prev_hash, 'hash': e.hash, 'body': e.chain_body()}
            for e in s.events.order_by('seq'))
    ok, bad = audit_chain.verify_chain(recs)
    last = s.events.order_by('-seq').first()
    if ok and s.event_seq and (last is None or last.hash != s.chain_head):
        return False, s.event_seq        # the end, or everything, was deleted
    return ok, bad


def build_report(s: ProctorSession) -> dict:
    policy = policy_for(s)
    eng = engine_for(s, policy)
    ok, bad = verify_chain(s)
    events = list(s.events.order_by('seq'))
    ev_by_event = {}
    for e in s.evidence.all():
        ev_by_event.setdefault(e.event_id, []).append(e)
    timeline = []
    for e in events:
        timeline.append({
            'seq': e.seq, 'at': datetime.fromtimestamp(e.ts, dt_tz.utc).isoformat(), 'source': e.source,
            'kind': e.kind, 'category': e.category, 'severity': e.severity, 'confidence': round(e.confidence, 3),
            'points': round(e.points, 2), 'counted': e.counted, 'strike': e.strike, 'action_after': e.action,
            'details': e.details, 'evidence_ids': [str(x.id) for x in ev_by_event.get(e.id, [])]})
    kinds: dict[str, int] = {}
    for e in events:
        if e.counted:
            kinds[e.kind] = kinds.get(e.kind, 0) + 1
    decision = eng.evaluate(time.time())
    duration = None
    if s.started_at:
        duration = ((s.ended_at or timezone.now()) - s.started_at).total_seconds()
    return {
        'schema': 'proctor-report/1',
        'session': {'id': str(s.id), 'interview_id': str(s.interview_id), 'external_ref': s.external_ref,
                    'state': s.state, 'verdict': s.verdict, 'risk_score': round(s.risk_score, 1),
                    'cumulative_score': round(s.cumulative_score, 1), 'strikes': s.strikes,
                    'max_strikes': policy.max_strikes, 'termination_reason': s.termination_reason,
                    'started_at': s.started_at, 'ended_at': s.ended_at, 'duration_s': duration,
                    'reconnects': s.reconnect_count},
        'policy': {'name': s.policy_name, 'version': s.policy_version, 'fingerprint': s.policy_fingerprint,
                   'drifted': policy.fingerprint() != s.policy_fingerprint, 'accommodations': s.accommodations,
                   'thresholds': {'warn': policy.warn_at, 'flag': policy.flag_at, 'terminate': policy.terminate_at}},
        'id_check': s.id_check,
        'attention': _attention(s),
        'consent': {'recorded_at': s.consent_at, 'version': s.consent_version},
        'summary': {'category_scores': decision.category_scores, 'signals_by_kind': kinds,
                    'top_reasons': eng.explain(), 'calibrated': bool((s.baseline or {}).get('ready'))},
        'coverage': {'frames_analyzed': s.frames_analyzed, 'frames_dropped': s.frames_dropped,
                     'video': None if s.video_coverage is None else round(s.video_coverage, 3),
                     'required': policy.min_video_coverage if policy.wants_video else None, 'duration_s': duration},
        'timeline': timeline,
        'evidence': [{'id': str(x.id), 'event_seq': next((t['seq'] for t in timeline if str(x.id) in t['evidence_ids']), None),
                      'source': x.source, 'sha256': x.sha256, 'size': x.size, 'created_at': x.created_at, 'expires_at': x.expires_at}
                     for x in s.evidence.all()],
        'integrity': {'chain_ok': ok, 'first_bad_index': bad, 'chain_head': s.chain_head, 'events': s.event_seq},
        'limitations': LIMITATIONS,
    }


# --------------------------------------------------------------------------- retention / erasure
def _drop(rows) -> int:
    """Delete rows together with their files. The file goes first, so a crash can be retried."""
    n = 0
    for row in rows.iterator(chunk_size=200):
        row.file.delete(save=False)
        row.delete()
        n += 1
    return n


def purge_expired(now: datetime | None = None) -> dict:
    now = now or timezone.now()
    stats = {'evidence': _drop(Evidence.objects.filter(expires_at__lt=now)),
             'recordings': _drop(Recording.objects.filter(expires_at__lt=now)), 'sessions': 0}
    from hiring.models import Invite
    from hiring.services import drop_resume, erase_invite
    for s in ProctorSession.objects.filter(retention_until__lt=now).iterator():
        # the invitation holds a name, an address and adjustments somebody asked for: it goes with the interview
        resume = s.interview.resume
        Invite.objects.filter(interview=s.interview_id).delete()
        delete_session_data(s)
        drop_resume(resume)
        stats['sessions'] += 1
    stats['invites'] = 0
    for inv in Invite.objects.select_related('resume', 'tenant').filter(interview=None, expires_at__lt=now - timedelta(days=1)).iterator():
        if inv.expires_at + timedelta(days=inv.tenant.evidence_retention_days or settings.PROCTOR['SESSION_RETENTION_DAYS']) < now:
            erase_invite(inv)                      # invited, never came
            stats['invites'] += 1
    stats['resumes'] = _drop(Resume.objects.filter(retention_until__lt=now))
    return stats


def delete_session_data(s: ProctorSession) -> None:
    """Hard erase (GDPR Art. 17, BIPA destruction): the interview with its transcript, recordings, scores and evidence."""
    for rows in (s.evidence.all(), s.interview.recordings.all()):
        for row in rows:
            row.file.delete(save=False)
    s.interview.delete()             # cascades to the session, events, evidence rows, transcript and scorecard
