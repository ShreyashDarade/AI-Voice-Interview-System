"""Jobs, invitations and the start of an interview."""
from __future__ import annotations

import hashlib
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from accounts import usage_services
from accounts.encryption import encrypt
from accounts.models import IdempotentRequest
from core.models import Interview, Resume
from llm.model_factory import ModelFactory
from proctoring import services as proctor
from proctoring import webhooks
from proctoring.models import ProctorSession, Tenant

from . import schedule_services as schedule
from .models import Competency, Invite, Job, JobQuestion, LetterCount


class HiringError(proctor.ProctorError):
    pass


#: Names end up in letters from this platform's address, so they are one line and hold no web address.
_ADDRESS = re.compile(r'://|\b[Ww][Ww][Ww]\.|[\w-]{3,}\.[A-Za-z]{2,}|[\w-]+\.[a-z]{2,}')          # "J.R.Smith" and "St.John" are names


def has_address(name: str) -> bool:
    return bool(_ADDRESS.search(name))


def one_line(name: str) -> str:
    """A person's name from another system; empty when it is something else."""
    text = ' '.join((name or '').split())[:80]
    return '' if has_address(text) else text


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# --------------------------------------------------------------------------- jobs
@transaction.atomic
def set_plan(job: Job, competencies: list[dict] | None, questions: list[dict] | None) -> None:
    """Replace the rubric and/or questions. Interviews already created keep their own snapshot."""
    if competencies is not None:
        job.competencies.all().delete()
        Competency.objects.bulk_create([Competency(job=job, position=i, **c) for i, c in enumerate(competencies)])
    if questions is not None:
        job.questions.all().delete()
        JobQuestion.objects.bulk_create([JobQuestion(job=job, position=i, **q) for i, q in enumerate(questions)])


def snapshot(job: Job) -> dict:
    return {
        'job': {'id': str(job.id), 'title': job.title, 'description': job.description},
        'competencies': list(job.competencies.values('name', 'description', 'weight', 'anchors')),
        'questions': [{'text': q.text, 'competency': q.competency, **({'exercise': q.exercise} if q.exercise else {})} for q in job.questions.all()],
    }


def require_ai(tenant: Tenant) -> None:
    if missing := ModelFactory(tenant).missing:
        raise HiringError('ai_key_required', f"Add an AI key first. Without one there is no model for: {', '.join(missing)}.", 412)


# --------------------------------------------------------------------------- invites
def invite_url(token: str) -> str:
    return f'{settings.APP_BASE_URL}/i/{token}'


@transaction.atomic
def create_invite(job: Job, *, name: str, email: str, days: int, user=None, language: str = '', accommodations=(),
                  external_ref: str = '', send_email: bool = True, starts_at=None, late_minutes: int = 15, timezone_name: str = '') -> tuple[Invite, str]:
    """Returns (invite, link). With ``starts_at`` the interview can only be held then; otherwise any time within ``days``. The link is only available now; the database keeps a hash of its token."""
    if job.status != Job.Status.OPEN:
        raise HiringError('job_not_open', 'Open the job before inviting candidates.')
    if not job.competencies.exists():
        raise HiringError('no_rubric', 'Add at least one competency to the job first.')
    require_ai(job.tenant)
    token = secrets.token_urlsafe(24)
    inv = Invite.objects.create(tenant=job.tenant, job=job, candidate_name=name, candidate_email=email, language=language,
                                accommodations=sorted(set(accommodations)), external_ref=external_ref, created_by=user,
                                token_hash=hash_token(token), starts_at=starts_at, late_minutes=late_minutes, timezone=timezone_name,
                                expires_at=schedule.closes(starts_at, late_minutes) if starts_at else timezone.now() + timedelta(days=days))
    if send_email:
        _try_email(inv, token)
    return inv, invite_url(token)


@transaction.atomic
def renew_invite(inv: Invite, days: int | None, send_email: bool = True) -> str:
    """New link for the same invite; the previous link stops working. Without ``days`` it ends when the old one would have."""
    Invite.objects.select_for_update().get(pk=inv.pk)
    inv.refresh_from_db()                          # the caller's copy may be older than the candidate's first click
    _take_back(inv)
    if inv.status == Invite.Status.REVOKED:
        raise HiringError('invite_revoked', 'This invitation was withdrawn. Create a new one.')
    if inv.starts_at and inv.expires_at < timezone.now():
        raise HiringError('time_passed', 'The agreed time has passed. Choose a new time first.')
    token = secrets.token_urlsafe(24)
    inv.token_hash, inv.resume_uploads = hash_token(token), 0
    if not inv.starts_at and days is not None:
        inv.expires_at = timezone.now() + timedelta(days=days)
    inv.status = Invite.Status.CREATED
    inv.save(update_fields=['token_hash', 'resume_uploads', 'expires_at', 'status'])
    if send_email:
        _try_email(inv, token)
    return invite_url(token)


@transaction.atomic
def reschedule(inv: Invite, *, starts_at, late_minutes: int, timezone_name: str, days: int) -> tuple[Invite, bool]:
    """Another time, or none (``starts_at`` empty). The candidate's link stays the same. Returns whether a letter tells them."""
    inv = Invite.objects.select_for_update().get(pk=inv.pk)
    _take_back(inv)
    if inv.status == Invite.Status.REVOKED:
        raise HiringError('invite_revoked', 'This invitation was withdrawn. Create a new one.')
    inv.starts_at, inv.late_minutes, inv.timezone, inv.reminded_at = starts_at, late_minutes, timezone_name, None
    inv.expires_at = schedule.closes(starts_at, late_minutes) if starts_at else timezone.now() + timedelta(days=days)
    inv.save()
    if settings.EMAIL_ENABLED and inv.emailed_at:
        try:
            _count_letter(inv)
        except HiringError:                        # enough letters: the new time counts all the same
            return inv, False
        from .tasks import send_time_changed_email
        send_time_changed_email.defer(invite_id=str(inv.id))
        return inv, True
    return inv, False


@transaction.atomic
def revoke(inv: Invite) -> Invite:
    inv = Invite.objects.select_for_update().get(pk=inv.pk)            # nobody begins in between
    _take_back(inv)
    inv.status = Invite.Status.REVOKED
    inv.save(update_fields=['status'])
    return inv


def _take_back(inv: Invite) -> None:
    """Somebody who agreed but never got past the camera check has no interview yet: it is thrown away, and the invitation is as it was before."""
    if inv.interview_id is None:
        return
    interview = Interview.objects.select_related('proctor_session').get(pk=inv.interview_id)
    session = ProctorSession.objects.select_for_update().get(interview=interview)
    if session.started_at or interview.status != Interview.Status.PENDING:
        raise HiringError('already_started', 'This candidate has already started.')
    inv.interview, inv.status = None, Invite.Status.OPENED
    inv.save(update_fields=['interview', 'status'])
    proctor.delete_session_data(session)


def _try_email(inv: Invite, token: str) -> None:
    try:
        _email(inv, token)
    except HiringError:                            # enough letters for today: the link itself is still handed out, to be sent by hand
        inv.email_status = ''
        inv.save(update_fields=['email_status'])


def remind(inv: Invite) -> bool:
    """A reminder with a fresh link; the original cannot be recovered from its hash. When no letter may go out, the old link stays as it is."""
    with transaction.atomic():
        inv = Invite.objects.select_for_update().select_related('tenant').get(pk=inv.pk)
        if inv.interview_id or inv.status not in (Invite.Status.CREATED, Invite.Status.OPENED) or inv.expires_at < timezone.now():
            return False
        token = secrets.token_urlsafe(24)
        try:
            _email(inv, token)                     # counts first, and refuses before anything has changed
        except HiringError:
            return False
        inv.token_hash, inv.reminded_at = hash_token(token), timezone.now()
        inv.save(update_fields=['token_hash', 'reminded_at'])
        return True


def _email(inv: Invite, token: str) -> None:
    if settings.EMAIL_ENABLED:
        _count_letter(inv)
        inv.email_status = 'queued'
        inv.save(update_fields=['email_status'])
        from .tasks import SEALED, send_invite_email
        # finished jobs stay in the queue's table for a while, so the link is not written there in the clear
        send_invite_email.defer(invite_id=str(inv.id), sealed=encrypt(token, inv.tenant_id, SEALED))


def _count_letter(inv: Invite) -> None:
    """Letters go out from this platform's address. They are counted for good: erasing invitations does not make room for more."""
    now = timezone.now()
    if inv.letter_at and now - inv.letter_at < timedelta(seconds=30) or inv.letters >= LETTERS_A_PERSON:
        raise HiringError('too_many_letters', 'This person was just written to.' if inv.letters < LETTERS_A_PERSON
                          else f'This person has already had {LETTERS_A_PERSON} letters about this interview. Send them the link yourself.', 429)
    people = [inv.created_by_id] if inv.created_by_id else inv.tenant.memberships.filter(role='owner').values_list('user_id', flat=True)
    counters = sorted([f'tenant:{inv.tenant_id}', *(f'user:{p}' for p in people)])            # always in the same order, so that two never wait for each other
    for who in counters:
        LetterCount.objects.get_or_create(who=who, day=now.date())
    if any(c.sent >= LETTERS_A_DAY for c in LetterCount.objects.select_for_update().filter(who__in=counters, day=now.date()).order_by('who')):
        raise HiringError('too_many_letters', f'At most {LETTERS_A_DAY} letters are sent a day. Go on tomorrow, or send the links yourself.', 429)
    LetterCount.objects.filter(who__in=counters, day=now.date()).update(sent=F('sent') + 1)
    inv.letters, inv.letter_at = inv.letters + 1, now
    inv.save(update_fields=['letters', 'letter_at'])


MAX_RESUME_UPLOADS, LETTERS_A_DAY, LETTERS_A_PERSON = 6, 500, 10


def count_resume_upload(inv: Invite) -> None:
    """Before a file is read. Reading runs on the hiring team's AI key, so a link is good for a few tries, counted in one step."""
    if inv.interview_id:
        raise HiringError('already_started', 'The interview has started, so the resume cannot be changed any more.')
    if not Invite.objects.filter(pk=inv.pk, resume_uploads__lt=MAX_RESUME_UPLOADS).update(resume_uploads=F('resume_uploads') + 1):
        raise HiringError('too_many_uploads', 'This link has been used for too many uploads. Ask the hiring team for a new one.', 429)


def attach_resume(inv: Invite, resume: Resume) -> None:
    """Reading takes seconds; in the meantime the interview may have begun or another upload may have finished."""
    with transaction.atomic():
        row = Invite.objects.select_for_update().get(pk=inv.pk)
        started, old = row.interview_id is not None, row.resume
        if not started:
            row.resume = resume
            row.save(update_fields=['resume'])
    drop_resume(resume if started else old)
    if started:
        raise HiringError('already_started', 'The interview has started, so the resume cannot be changed any more.')


def find_invite(token: str) -> Invite:
    inv = Invite.objects.select_related('job', 'tenant', 'interview__proctor_session', 'resume').filter(
        token_hash=hash_token(token), tenant__is_active=True).first()
    if inv is None:
        raise HiringError('invite_not_found', 'This link is not valid.', 404)
    if inv.status == Invite.Status.REVOKED:
        raise HiringError('invite_revoked', 'This invitation was withdrawn.', 410)
    if inv.interview_id is None and inv.status in (Invite.Status.STARTED, Invite.Status.FINISHED):
        raise HiringError('interview_ended', 'This interview is over, and its data has been deleted.', 410)
    waiting = inv.interview_id is None or inv.interview.status == Interview.Status.PENDING
    # agreeing does not stop the clock; whoever is at the camera check gets a few minutes more
    if waiting and inv.expires_at + timedelta(minutes=schedule.DOOR_MINUTES if inv.interview_id else 0) < timezone.now():
        raise HiringError('invite_expired', 'The time for this interview has passed. Ask the hiring team for a new one.' if inv.starts_at
                          else 'This link has expired. Ask the hiring team for a new one.', 410)
    if inv.interview_id is None and inv.job.status != Job.Status.OPEN:
        raise HiringError('job_not_open', 'This job does not take interviews at the moment. Ask the hiring team about it.', 410)
    return inv


# --------------------------------------------------------------------------- interviews
@transaction.atomic
def begin(token: str) -> tuple[Interview, ProctorSession]:
    """Create the interview for an invite, or return the one that is still open (a reload, or another device)."""
    inv = Invite.objects.select_for_update().get(pk=find_invite(token).pk)
    if inv.status == Invite.Status.REVOKED or inv.token_hash != hash_token(token):
        raise HiringError('invite_revoked', 'This invitation was withdrawn.', 410)           # in the moment before the row was locked
    if inv.interview_id:
        interview = Interview.objects.select_related('proctor_session').get(pk=inv.interview_id)
        if interview.status in Interview.ENDED:
            raise HiringError('interview_ended', 'This interview is finished.', 410)
        if interview.status == Interview.Status.PENDING and interview.created_at < timezone.now() - timedelta(hours=4):
            keep_daily_limit(inv.tenant, interview.duration_minutes, exclude=interview.pk)              # agreed on another day: its minutes count today
        if interview.status == Interview.Status.IN_PROGRESS:
            proctor.coming_back(interview.proctor_session.pk)
        return interview, interview.proctor_session
    if inv.starts_at and timezone.now() < schedule.door_opens(inv.starts_at):
        raise HiringError('too_early', f'Your interview starts on {schedule.spoken(inv.starts_at, inv.timezone)}. You can come in {schedule.DOOR_MINUTES} minutes before.')
    job = inv.job
    if inv.resume_id is None:
        raise HiringError('resume_required', 'Upload your resume first.', 412)
    if ModelFactory(inv.tenant).missing and inv.tenant.kind != Tenant.Kind.PRACTICE:
        # the candidate can do nothing about a missing or refused key, and should not read about it
        raise HiringError('interviewer_unavailable', f'The interviewer is not available at the moment. Your link and your resume are kept: try again later, or tell {inv.tenant.name}.', 503)
    interview, session = create_interview(
        tenant=inv.tenant, job=job, resume=inv.resume, name=inv.candidate_name, email=inv.candidate_email,
        language=inv.language or job.language, accommodations=inv.accommodations, external_ref=inv.external_ref,
        starts_at=inv.starts_at, start_by=inv.expires_at + timedelta(minutes=schedule.DOOR_MINUTES) if inv.starts_at else None)
    inv.interview = interview
    inv.save(update_fields=['interview'])
    return interview, session


@transaction.atomic
def create_interview(*, tenant: Tenant, job: Job | None, resume: Resume, name: str, email: str, language: str,
                     level: str = '', minutes: int | None = None, policy: str | None = None, overrides: dict | None = None,
                     accommodations=(), external_ref: str = '', starts_at=None, start_by=None) -> tuple[Interview, ProctorSession]:
    overrides = dict(overrides or {})
    if overrides.get('require_id') and not settings.PROCTOR['ENABLE_IDENTITY']:
        raise HiringError('not_available', 'The identity document check is switched off on this server.', 400)
    if job is not None and job.require_screen_share:
        overrides.setdefault('require_screen_share', True)
    if job is not None and job.require_side_camera:
        overrides.setdefault('require_side_camera', True)
    if job is not None and job.require_id and settings.PROCTOR['ENABLE_IDENTITY']:
        overrides.setdefault('require_id', True)
    require_ai(tenant)
    keep_daily_limit(tenant, minutes or (job.duration_minutes if job else 30))
    voices = ModelFactory(tenant).voices()
    plan = {**(snapshot(job) if job else {}), **({'practice': True} if tenant.kind == Tenant.Kind.PRACTICE else {}), 'voice_model': f'{voices[0].provider}:{voices[0].model}',
            'voice_providers': list(dict.fromkeys(v.provider for v in voices)),
            **({'starts_at': starts_at.isoformat(), 'start_by': start_by.isoformat()} if starts_at else {})}
    interview = Interview.objects.create(
        tenant=tenant, job=job, resume=resume, candidate_name=name or (resume.candidate_name if resume else ''),
        candidate_email=email, language=language,
        experience_level=level or (job.experience_level if job else Interview._meta.get_field('experience_level').default),
        duration_minutes=minutes or (job.duration_minutes if job else 30), plan=plan)
    session = proctor.create_session(interview=interview, tenant=tenant, policy_name=policy or (job.policy_name if job else None),
                                     overrides=overrides, accommodations=accommodations, external_ref=external_ref)
    return interview, session


def keep_daily_limit(tenant: Tenant, minutes: int, exclude=None) -> None:
    """The owner's cap on interview minutes a day. Interviews that are open now count with their full length."""
    if ModelFactory(tenant).daily_minutes is None:
        return
    Tenant.objects.select_for_update().get(pk=tenant.pk)                # two candidates cannot both take the last minutes
    running = Interview.objects.filter(tenant=tenant).exclude(pk=exclude).filter(
        Q(status=Interview.Status.IN_PROGRESS) | Q(status=Interview.Status.PENDING, created_at__gte=timezone.now() - timedelta(hours=4))
    ).aggregate(m=Sum('duration_minutes'))['m'] or 0
    if usage_services.minutes_left(tenant.pk) - running < minutes:
        raise HiringError('daily_limit', 'No more interviews can start today. Please try again tomorrow, or contact whoever invited you.', 429)


# --------------------------------------------------------------------------- erasure
def drop_resume(resume: Resume | None) -> None:
    """The file and what was read from it, unless another interview or invitation still uses it."""
    if resume is not None and not resume.interviews.exists() and not Invite.objects.filter(resume=resume).exists():
        resume.file.delete(save=False)
        resume.delete()


def _remember_erasure(invites) -> None:
    """An automatic import must not bring somebody back whose data was erased. Only a hash of their application is kept."""
    from integrations.models import AtsCandidateLink, AtsJobLink, erased_mark
    for link in AtsCandidateLink.objects.select_related('job_link').filter(invite__in=invites):
        row = AtsJobLink.objects.select_for_update().get(pk=link.job_link_id)
        row.erased = [*row.erased, erased_mark(row, link.external_application_id)]
        row.save(update_fields=['erased'])


@transaction.atomic
def erase_interview(interview: Interview) -> None:
    """Everything one interview produced, with its invitation and resume. The only way an interview is erased on request."""
    session, resume, job = interview.proctor_session, interview.resume, interview.job
    if session.started_at and not session.is_terminal:
        raise HiringError('interview_active', 'End the interview first.')
    practice = (interview.plan or {}).get('practice')
    _remember_erasure(Invite.objects.filter(interview=interview))
    IdempotentRequest.objects.filter(tenant=interview.tenant_id).delete()          # a repeated request must not bring back a name or a link
    Invite.objects.filter(interview=interview).delete()
    proctor.delete_session_data(session)
    drop_resume(resume)
    if job is not None and practice and not job.invites.exists() and not job.interviews.exists():
        job.delete()                     # a practice round's job exists only for the round


@transaction.atomic
def erase_invite(inv: Invite) -> None:
    """Name, address and resume of somebody who was invited but never began."""
    if inv.interview_id:
        raise HiringError('already_started', 'This candidate has an interview. Erase that instead.')
    resume = inv.resume
    _remember_erasure([inv.pk])
    IdempotentRequest.objects.filter(tenant=inv.tenant_id).delete()
    inv.delete()
    drop_resume(resume)


def erase_person(tenant: Tenant, email: str) -> int:
    """Everything a hiring team holds about one person. Returns the number of interviews and invitations."""
    interviews = list(Interview.objects.filter(tenant=tenant, candidate_email__iexact=email).select_related('proctor_session', 'resume', 'job'))
    if any(i.proctor_session.started_at and not i.proctor_session.is_terminal for i in interviews):
        raise HiringError('interview_active', 'One of their interviews is running. End it first.')
    for i in interviews:
        erase_interview(i)
    invites = list(Invite.objects.filter(tenant=tenant, candidate_email__iexact=email).select_related('resume'))
    for inv in invites:
        erase_invite(inv)
    loose = [r for r in Resume.objects.filter(tenant=tenant, email__iexact=email) if not r.interviews.exists()]
    for r in loose:                                # uploaded, and never used for an interview
        drop_resume(r)
    return len(interviews) + len(invites) + len(loose)


def notify_scored(interview: Interview, status: str, overall: float | None) -> None:
    webhooks.queue(interview.tenant, 'interview.scored', {'interview_id': str(interview.id), 'external_ref': interview.proctor_session.external_ref, 'status': status, 'overall': overall},
                   session=interview.proctor_session)              # erased together with the interview
    from integrations.result_push_services import queue_result_push
    queue_result_push(interview)
