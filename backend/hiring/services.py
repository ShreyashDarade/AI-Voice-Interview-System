"""Jobs, invitations and the start of an interview."""
from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.models import Interview, Resume
from llm.model_factory import ModelFactory
from proctoring import services as proctor
from proctoring import webhooks
from proctoring.models import ProctorSession, Tenant

from .models import Competency, Invite, Job, JobQuestion


class HiringError(proctor.ProctorError):
    pass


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
                  external_ref: str = '', send_email: bool = True) -> tuple[Invite, str]:
    """Returns (invite, link). The link is only available now; the database keeps a hash of its token."""
    if job.status != Job.Status.OPEN:
        raise HiringError('job_not_open', 'Open the job before inviting candidates.')
    if not job.competencies.exists():
        raise HiringError('no_rubric', 'Add at least one competency to the job first.')
    require_ai(job.tenant)
    token = secrets.token_urlsafe(24)
    inv = Invite.objects.create(tenant=job.tenant, job=job, candidate_name=name, candidate_email=email, language=language,
                                accommodations=sorted(set(accommodations)), external_ref=external_ref, created_by=user,
                                token_hash=hash_token(token), expires_at=timezone.now() + timedelta(days=days))
    if send_email:
        _email(inv, token)
    return inv, invite_url(token)


@transaction.atomic
def renew_invite(inv: Invite, days: int, send_email: bool = True) -> str:
    """New link for the same invite; the previous link stops working."""
    if inv.interview_id:
        raise HiringError('already_started', 'This candidate has already started.')
    token = secrets.token_urlsafe(24)
    inv.token_hash, inv.expires_at = hash_token(token), timezone.now() + timedelta(days=days)
    inv.status = Invite.Status.CREATED
    inv.save()
    if send_email:
        _email(inv, token)
    return invite_url(token)


def _email(inv: Invite, token: str) -> None:
    if settings.EMAIL_ENABLED:
        from .tasks import send_invite_email
        send_invite_email.defer(invite_id=str(inv.id), url=invite_url(token))


def find_invite(token: str) -> Invite:
    inv = Invite.objects.select_related('job', 'tenant', 'interview__proctor_session', 'resume').filter(
        token_hash=hash_token(token), tenant__is_active=True).first()
    if inv is None:
        raise HiringError('invite_not_found', 'This link is not valid.', 404)
    if inv.status == Invite.Status.REVOKED:
        raise HiringError('invite_revoked', 'This invitation was withdrawn.', 410)
    if inv.interview_id is None and inv.expires_at < timezone.now():
        raise HiringError('invite_expired', 'This link has expired. Ask the hiring team for a new one.', 410)
    return inv


# --------------------------------------------------------------------------- interviews
@transaction.atomic
def begin(token: str) -> tuple[Interview, ProctorSession]:
    """Create the interview for an invite, or return the one that is still open (a reload, or another device)."""
    inv = Invite.objects.select_for_update().get(pk=find_invite(token).pk)
    if inv.interview_id:
        interview = Interview.objects.select_related('proctor_session').get(pk=inv.interview_id)
        if interview.status in Interview.ENDED:
            raise HiringError('interview_ended', 'This interview is finished.', 410)
        return interview, interview.proctor_session
    job = inv.job
    if job.require_resume and inv.resume_id is None:
        raise HiringError('resume_required', 'Upload your resume first.', 412)
    interview, session = create_interview(
        tenant=inv.tenant, job=job, resume=inv.resume, name=inv.candidate_name, email=inv.candidate_email,
        language=inv.language or job.language, accommodations=inv.accommodations, external_ref=inv.external_ref)
    inv.interview = interview
    inv.save(update_fields=['interview'])
    return interview, session


@transaction.atomic
def create_interview(*, tenant: Tenant, job: Job | None, resume: Resume | None, name: str, email: str, language: str,
                     level: str = '', minutes: int | None = None, policy: str | None = None, overrides: dict | None = None,
                     accommodations=(), external_ref: str = '') -> tuple[Interview, ProctorSession]:
    overrides = dict(overrides or {})
    if job is not None and job.require_screen_share:
        overrides.setdefault('require_screen_share', True)
    if job is not None and job.require_side_camera:
        overrides.setdefault('require_side_camera', True)
    if job is not None and job.require_id:
        overrides.setdefault('require_id', True)
    require_ai(tenant)
    voices = ModelFactory(tenant).voices()
    plan = {**(snapshot(job) if job else {}), **({'practice': True} if tenant.kind == Tenant.Kind.PRACTICE else {}), 'voice_model': f'{voices[0].provider}:{voices[0].model}',
            'voice_providers': list(dict.fromkeys(v.provider for v in voices))}
    interview = Interview.objects.create(
        tenant=tenant, job=job, resume=resume, candidate_name=name or (resume.candidate_name if resume else ''),
        candidate_email=email or (resume.email if resume else ''), language=language,
        experience_level=level or (job.experience_level if job else Interview._meta.get_field('experience_level').default),
        duration_minutes=minutes or (job.duration_minutes if job else 30), plan=plan)
    session = proctor.create_session(interview=interview, tenant=tenant, policy_name=policy or (job.policy_name if job else None),
                                     overrides=overrides, accommodations=accommodations, external_ref=external_ref)
    return interview, session


def notify_scored(interview: Interview, status: str, overall: float | None) -> None:
    webhooks.queue(interview.tenant, 'interview.scored', {'interview_id': str(interview.id), 'status': status, 'overall': overall})
    from integrations.result_push_services import queue_result_push
    queue_result_push(interview)
