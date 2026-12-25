"""Writing an interview's outcome back to the ATS: overall score, a person's decision and a link. Never integrity data."""
from __future__ import annotations

import hashlib

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.models import Interview, Scorecard

from . import connection_services
from .ats_errors import AtsError
from .models import AtsCandidateLink, AtsConnection


def queue_result_push(interview: Interview) -> None:
    """Call when a scorecard is ready or a person has decided, inside the transaction that saved it.

    Does nothing for an interview that did not come from an ATS.
    """
    link = AtsCandidateLink.objects.filter(invite__interview_id=interview.pk).exclude(
        job_link__connection__status=AtsConnection.Status.DISCONNECTED).first()
    if link is not None:
        _queue(link)


def _queue(link: AtsCandidateLink) -> None:
    from .tasks import push_result
    with transaction.atomic():
        AtsCandidateLink.objects.filter(pk=link.pk).update(push_status=AtsCandidateLink.PushStatus.PENDING, push_error='')
        push_result.configure(lock=f'ats-push:{link.pk}').defer(link_id=str(link.pk))


def retry_push(link: AtsCandidateLink) -> None:
    """Send again on request, even if the same note went before (it may have been deleted there)."""
    connection_services.credentials_of(link.job_link.connection)
    with transaction.atomic():
        AtsCandidateLink.objects.filter(pk=link.pk).update(pushed_fingerprint='')
        _queue(link)


def compose_note(interview: Interview) -> str | None:
    """None while there is neither a score nor a decision.

    Only these fields go out. The summary, concerns, reviewer notes, how the interview ended and everything the
    proctoring produced stay here.
    """
    card = Scorecard.objects.filter(interview=interview, status__in=[Scorecard.Status.READY, Scorecard.Status.INSUFFICIENT]).first()
    review = interview.reviews.order_by('-created_at', '-id').first()
    if card is None and review is None:
        return None
    score, origin = None, 'drafted by AI from the interview transcript'
    if card is not None:
        score = card.overall
        if review and review.score_overrides:
            pairs = [(review.score_overrides.get(s.competency, s.score), s.weight) for s in card.scores.all()]
            pairs = [(v, w) for v, w in pairs if v is not None]
            if pairs:
                score, origin = sum(v * w for v, w in pairs) / sum(w for _, w in pairs), 'adjusted by the reviewer'
    title = ((interview.plan or {}).get('job') or {}).get('title', '')
    return '\n'.join([
        f'AI voice interview result{f": {title}" if title else ""}',
        f'Overall score: {score:.1f} of 5 ({origin})' if score is not None else 'Overall score: not available',
        f'Decision: {review.get_decision_display()} (recorded by a person)' if review else 'Decision: not recorded yet',
        f'Interview: {settings.APP_BASE_URL}/app/interviews/{interview.pk}',
    ])


def run_result_push(link_id: str) -> None:
    link = AtsCandidateLink.objects.select_related('job_link__connection', 'invite__interview').filter(pk=link_id).first()
    if link is None:
        return
    conn = link.job_link.connection
    if conn.status == AtsConnection.Status.DISCONNECTED:
        _finish(link, AtsCandidateLink.PushStatus.FAILED, error=f'{conn.get_provider_display()} was disconnected.')
        return
    interview = link.invite.interview
    text = compose_note(interview) if interview else None
    if text is None:
        _finish(link, AtsCandidateLink.PushStatus.NONE)
        return
    fingerprint = hashlib.sha256(text.encode()).hexdigest()
    if fingerprint == link.pushed_fingerprint:
        _finish(link, AtsCandidateLink.PushStatus.SENT)
        return
    with connection_services.using(conn) as adapter:
        adapter.write_result(candidate_id=link.external_candidate_id, application_id=link.external_application_id, text=text)
    _finish(link, AtsCandidateLink.PushStatus.SENT, pushed_fingerprint=fingerprint, pushed_at=timezone.now())


def record_push_failure(link_id: str, exc: Exception, *, will_retry: bool) -> None:
    message = str(exc) if isinstance(exc, AtsError) else 'Something went wrong on our side.'
    AtsCandidateLink.objects.filter(pk=link_id).update(
        push_status=AtsCandidateLink.PushStatus.PENDING if will_retry else AtsCandidateLink.PushStatus.FAILED,
        push_error=message[:300])


def _finish(link: AtsCandidateLink, status: str, *, error: str = '', **fields) -> None:
    AtsCandidateLink.objects.filter(pk=link.pk).update(push_status=status, push_error=error, **fields)
