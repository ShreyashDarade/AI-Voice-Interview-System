"""
Practice interviews. A student picks a role and starts; the same interviewer, room and scoring as for hiring are used.

Behind the scenes a practice round is a job with one invite in the student's own workspace, so everything the candidate page
can do (resume, reconnect, coding) works unchanged. Nobody else can see that workspace.
"""
from __future__ import annotations

import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from core.models import Interview, Resume
from llm.model_factory import ModelFactory

from . import services
from .models import Invite, Job

LINK_DAYS = 30


def draft_round(tenant, user, *, name: str, role: str, description: str, level: str, language: str, minutes: int, coding: bool, resume: Resume | None) -> tuple[Invite, str]:
    """Write questions for the role, then create the round. The model calls happen before anything is stored."""
    from llm.exercise_drafting import draft_exercise
    from llm.rubric_drafting import draft_plan
    services.require_ai(tenant)
    factory = ModelFactory(tenant)
    plan = draft_plan(factory, title=role, description=description, level=level, minutes=max(5, minutes - 8) if coding else minutes, language=language)
    questions = plan['questions']
    if coding:
        exercise = draft_exercise(factory, title=role, description=description or role, level=level, language=language)
        questions.insert(min(1, len(questions)), {**exercise, 'competency': plan['competencies'][0]['name']})
    with transaction.atomic():
        job = Job.objects.create(tenant=tenant, title=role, description=description, status=Job.Status.OPEN, experience_level=level, language=language,
                                 duration_minutes=minutes, require_resume=False, policy_name='practice', created_by=user)
        services.set_plan(job, plan['competencies'], questions)
        return new_round(job, user, name=name, resume=resume)


def new_round(job: Job, user, *, name: str, resume: Resume | None) -> tuple[Invite, str]:
    inv, _ = services.create_invite(job, name=name, email=user.email, days=LINK_DAYS, user=user, send_email=False)
    if resume is not None:
        inv.resume = resume
        inv.save(update_fields=['resume'])
    return inv, open_link(inv)


@transaction.atomic
def open_link(inv: Invite) -> str:
    """A fresh link to a round that is not finished. Unlike a hiring invite it may be renewed after the start: only the student has it."""
    inv = Invite.objects.select_for_update(of=('self',)).select_related('interview').get(pk=inv.pk)
    if inv.interview is not None and inv.interview.status in Interview.ENDED:
        raise services.HiringError('interview_ended', 'This round is finished. Start another one.')
    token = secrets.token_urlsafe(24)
    inv.token_hash, inv.expires_at = services.hash_token(token), timezone.now() + timedelta(days=LINK_DAYS)
    inv.save(update_fields=['token_hash', 'expires_at'])
    return services.invite_url(token)
