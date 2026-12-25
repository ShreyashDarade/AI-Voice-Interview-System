"""Background jobs: finishing and scoring interviews, invitation e-mails."""
from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone
from procrastinate import RetryStrategy
from procrastinate.contrib.django import app

from core.models import CompetencyScore, Interview, Scorecard
from llm import LLMUnavailable

from . import schedule_services as schedule
from . import services
from .models import Invite, Job

logger = logging.getLogger(__name__)
SCORING_ATTEMPTS = 4


@app.task(name='interviews.finish', queue='default')
def finish_interview(interview_id: str):
    """Runs a few seconds after the end, once the socket has written the last turn."""
    interview = Interview.objects.filter(pk=interview_id).first()
    if interview is None:
        return
    Invite.objects.filter(interview=interview).update(status=Invite.Status.FINISHED)
    if (interview.plan or {}).get('competencies'):
        request_scoring(interview)


def _final_code(interview: Interview) -> list:
    """The last submission of each exercise: the one reviewers see."""
    return list({s.question: s for s in interview.submissions.filter(final=True).order_by('id')}.values())


def request_scoring(interview: Interview) -> None:
    with transaction.atomic():
        Scorecard.objects.update_or_create(interview=interview, defaults={'status': Scorecard.Status.PENDING, 'error': ''})
        score_interview.defer(interview_id=str(interview.id))


@app.task(name='interviews.score', queue='ai', pass_context=True,
          retry=RetryStrategy(max_attempts=SCORING_ATTEMPTS, exponential_wait=5, retry_exceptions={LLMUnavailable}))
def score_interview(context, interview_id: str):
    from llm import transcript_scoring
    from llm.model_factory import ModelFactory
    interview = Interview.objects.select_related('tenant').filter(pk=interview_id).first()
    if interview is None:
        return
    try:
        result = transcript_scoring.score_interview(ModelFactory(interview.tenant), list(interview.turns.all()), interview.plan,
                                         interview.get_experience_level_display(), interview.candidate_name,
                                         _final_code(interview))
    except LLMUnavailable as exc:
        if context.job.attempts < SCORING_ATTEMPTS:
            raise
        Scorecard.objects.filter(interview=interview).update(status=Scorecard.Status.FAILED, error=str(exc)[:255], updated_at=timezone.now())
        services.notify_scored(interview, 'failed', None)
        return
    with transaction.atomic():
        status = Scorecard.Status.READY if result else Scorecard.Status.INSUFFICIENT
        fields = {k: result[k] for k in ('overall', 'answers', 'summary', 'strengths', 'concerns', 'model', 'prompt_version')} if result else {}
        card, _ = Scorecard.objects.update_or_create(interview=interview, defaults={'status': status, 'error': '', **fields})
        card.scores.all().delete()
        CompetencyScore.objects.bulk_create([CompetencyScore(scorecard=card, position=i, **s)
                                             for i, s in enumerate(result['scores'] if result else [])])
        services.notify_scored(interview, status, card.overall)
        if result and (interview.plan or {}).get('practice'):
            Scorecard.objects.filter(pk=card.pk).update(coaching=None)
            coach_practice.defer(interview_id=str(interview.id))


@app.task(name='interviews.coach', queue='ai', pass_context=True,
          retry=RetryStrategy(max_attempts=SCORING_ATTEMPTS, exponential_wait=5, retry_exceptions={LLMUnavailable}))
def coach_practice(context, interview_id: str):
    from llm.model_factory import ModelFactory
    from llm.practice_coaching import coach
    interview = Interview.objects.select_related('tenant').filter(pk=interview_id).first()
    if interview is None:
        return
    try:
        advice = coach(ModelFactory(interview.tenant), list(interview.turns.all()), _final_code(interview), interview.plan, interview.language)
    except LLMUnavailable as exc:
        if context.job.attempts < SCORING_ATTEMPTS:
            raise
        advice = {'error': str(exc)[:255]}
    Scorecard.objects.filter(interview=interview).update(coaching=advice, updated_at=timezone.now())


@app.task(name='invites.email', queue='default', retry=RetryStrategy(max_attempts=5, exponential_wait=6))
def send_invite_email(invite_id: str, url: str):
    inv = Invite.objects.select_related('job', 'tenant').filter(pk=invite_id).first()
    if inv is None or inv.status == Invite.Status.REVOKED \
            or services.hash_token(url.rsplit('/', 1)[-1]) != inv.token_hash:
        return                                   # withdrawn, or replaced by a newer link
    job, org = inv.job, inv.tenant.name
    when = (f'It takes place on {schedule.spoken(inv.starts_at, inv.timezone)}. You can come in {schedule.DOOR_MINUTES} minutes before to check your camera, and at most '
            f'{inv.late_minutes} minutes late.\n\nUse this link:\n{url}\n\nThe appointment is attached for your calendar.\n\n' if inv.starts_at
            else f'Start here, any time before {inv.expires_at:%d %B %Y}:\n{url}\n\n')
    mail = EmailMessage(
        subject=f'{org}: your interview for {job.title}',
        body=(f'Hi {inv.candidate_name},\n\n{org} invites you to a voice interview for the {job.title} role. An AI interviewer '
              f'leads the conversation and a person at {org} reviews it.\n\n'
              f'It takes about {job.duration_minutes} minutes. You need a computer with a camera and microphone, and a quiet room.\n\n{when}'
              f'If you need an adjustment, or prefer not to be interviewed by AI, reply to this e-mail before you start.\n'),
        to=[inv.candidate_email])
    if inv.starts_at:
        mail.attach('interview.ics', _calendar(inv, f'Join here: {url}'), 'text/calendar')
    mail.send()
    Invite.objects.filter(pk=inv.pk).update(emailed_at=timezone.now())


def _calendar(inv: Invite, description: str) -> bytes:
    return schedule.calendar_file(uid=f'{inv.id}@ai-voice-interview', title=f'Interview: {inv.job.title}, {inv.tenant.name}', starts_at=inv.starts_at,
                                  minutes=inv.job.duration_minutes, description=description)


@app.task(name='invites.time_changed', queue='default', retry=RetryStrategy(max_attempts=5, exponential_wait=6))
def send_time_changed_email(invite_id: str):
    inv = Invite.objects.select_related('job', 'tenant').filter(pk=invite_id).first()
    if inv is None or inv.status == Invite.Status.REVOKED or inv.interview_id:
        return
    when = f'on {schedule.spoken(inv.starts_at, inv.timezone)}' if inv.starts_at else f'at any time before {inv.expires_at:%d %B %Y}'
    mail = EmailMessage(subject=f'New time for your {inv.job.title} interview', to=[inv.candidate_email],
                        body=f'Hi {inv.candidate_name},\n\nyour interview with {inv.tenant.name} now takes place {when}.\n\nThe link you already have stays the same.\n')
    if inv.starts_at:
        mail.attach('interview.ics', _calendar(inv, 'Use the link from your invitation.'), 'text/calendar')
    mail.send()


@app.periodic(cron='0 * * * *')
@app.task(name='invites.remind', queue='default', queueing_lock='invites.remind')
def remind(timestamp: int):
    """One reminder with a fresh link, a day before the invitation expires."""
    if not settings.EMAIL_ENABLED:
        return
    now = timezone.now()
    for inv in Invite.objects.filter(status__in=[Invite.Status.CREATED, Invite.Status.OPENED], interview=None, reminded_at=None, job__status=Job.Status.OPEN,
                                     emailed_at__lt=now - timedelta(days=1), expires_at__range=(now, now + timedelta(days=1))):
        Invite.objects.filter(pk=inv.pk).update(reminded_at=now)
        # the original link cannot be recovered from its hash, so the reminder carries a new one
        try:
            services.renew_invite(inv, days=None)
        except services.HiringError:
            continue                               # started or withdrawn a moment ago
