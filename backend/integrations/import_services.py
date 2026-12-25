"""Bringing their jobs in as draft jobs, and their candidates in as invites."""
from __future__ import annotations

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.utils import timezone
from procrastinate.contrib.django.models import ProcrastinateJob

from hiring import services as hiring
from hiring.models import Job

from . import connection_services
from .ats_errors import AtsError, AtsRejected
from .models import AtsCandidateLink, AtsConnection, AtsJobLink, erased_mark

#: How many skipped people a summary names; all of them are counted.
NAMED_SKIPS = 50


def import_job(conn: AtsConnection, external_job_id: str, user=None) -> tuple[AtsJobLink, bool]:
    """Their job as a draft of ours. Importing the same job again returns the first one."""
    existing = AtsJobLink.objects.select_related('job').filter(connection=conn, external_job_id=external_job_id).first()
    if existing:
        return existing, False
    with connection_services.using(conn) as adapter:
        theirs = adapter.get_job(external_job_id)
    try:
        with transaction.atomic():
            job = Job.objects.create(tenant=conn.tenant, title=theirs.title[:160] or 'Untitled job',
                                     department=theirs.department[:120], location=theirs.location[:120],
                                     description=theirs.description[:12000], created_by=user)
            link = AtsJobLink.objects.create(connection=conn, job=job, external_job_id=external_job_id,
                                             external_job_title=theirs.title[:255])
    except IntegrityError:                                    # two people imported it at once
        return AtsJobLink.objects.select_related('job').get(connection=conn, external_job_id=external_job_id), False
    return link, True


def _check_job_takes_invites(job: Job) -> None:
    if job.status != Job.Status.OPEN:
        raise AtsRejected('Open the job before importing candidates.', 'job_not_open', 409)
    if not job.competencies.exists():
        raise AtsRejected('Add at least one competency to the job first.', 'no_rubric', 409)
    hiring.require_ai(job.tenant)                             # an invite is refused without a usable model


def request_candidate_import(link: AtsJobLink, *, stage_id: str, days: int, send_email: bool, auto_import: bool,
                             user=None) -> None:
    """Remember the choice and queue the import."""
    _check_job_takes_invites(link.job)
    with connection_services.using(link.connection) as adapter:
        stage = next((s for s in adapter.list_stages(link.external_job_id) if s.id == stage_id), None)
    if stage is None:
        raise AtsRejected('That stage is not part of this job.', 'unknown_stage', 400)
    with transaction.atomic():
        AtsJobLink.objects.filter(pk=link.pk).update(
            stage_id=stage.id, stage_name=stage.name[:160], invite_days=days, send_email=send_email, auto_import=auto_import,
            imported_by=user, import_status=AtsJobLink.ImportStatus.QUEUED, import_summary={})
        queue_import(link.pk)


def queue_import(link_id) -> None:
    """One waiting import per job link is enough: it reads the whole stage when it runs.

    Not a ``queueing_lock``: a failed run goes back to "todo" to be retried, which would then collide with a newer
    job holding the same lock and leave the old one stuck. A rare double is harmless, since importing is idempotent.
    """
    from .tasks import import_candidates
    if ProcrastinateJob.objects.filter(task_name=import_candidates.name, status='todo', args__link_id=str(link_id)).exists():
        return
    import_candidates.configure(lock=f'ats-import:{link_id}').defer(link_id=str(link_id))


def run_candidate_import(link_id: str) -> dict | None:
    """Invite everyone in the chosen stage who has not been invited through this link. Safe to repeat."""
    link = AtsJobLink.objects.select_related('connection__tenant', 'job__tenant', 'imported_by').filter(pk=link_id).first()
    if link is None or not link.stage_id:
        return None
    AtsJobLink.objects.filter(pk=link.pk).update(import_status=AtsJobLink.ImportStatus.RUNNING)
    _check_job_takes_invites(link.job)
    with connection_services.using(link.connection) as adapter:
        people = adapter.list_candidates(link.external_job_id, link.stage_id)

    from django.conf import settings
    summary = {'found': len(people), 'invited': 0, 'already_invited': 0, 'skipped': 0, 'skipped_people': [],
               # without e-mail, a recruiter gets each link with the invite's "renew" action
               'emails_queued': bool(link.send_email and settings.EMAIL_ENABLED)}

    def skip(person, reason):
        summary['skipped'] += 1
        if len(summary['skipped_people']) < NAMED_SKIPS:
            summary['skipped_people'].append({'name': hiring.one_line(person.name) if person else 'Somebody', 'reason': reason})

    for person in people:
        with transaction.atomic():
            row = AtsJobLink.objects.select_for_update().get(pk=link.pk)      # two imports cannot invite the same person
            if erased_mark(link, person.application_id) in row.erased:
                skip(None, 'was erased here on request; invite them by hand if they want that')
                continue
            if AtsCandidateLink.objects.filter(job_link=link, external_application_id=person.application_id).exists():
                summary['already_invited'] += 1
                continue
            try:
                validate_email(person.email)
                if len(person.email) > 254:
                    raise ValidationError('too long')
            except ValidationError:
                skip(person, 'no usable e-mail address')
                continue
            try:
                with transaction.atomic():
                    invite, _ = hiring.create_invite(
                        link.job, name=hiring.one_line(person.name) or person.email.split('@')[0][:80], email=person.email, days=link.invite_days,
                        user=link.imported_by, external_ref=f'{link.connection.provider}:{person.application_id}'[:128],
                        send_email=link.send_email)
                    if summary['emails_queued'] and invite.email_status != 'queued':
                        # nobody sees the link here, so without a letter this person would count as invited and never hear of it
                        raise hiring.HiringError('too_many_letters', 'no more letters can be sent today; import again tomorrow')
            except hiring.HiringError as exc:
                skip(person, str(exc))
                continue
            AtsCandidateLink.objects.create(job_link=link, invite=invite, external_application_id=person.application_id,
                                            external_candidate_id=person.candidate_id)
            summary['invited'] += 1
    AtsJobLink.objects.filter(pk=link.pk).update(import_status=AtsJobLink.ImportStatus.DONE, import_summary=summary,
                                                 imported_at=timezone.now())
    return summary


def record_import_failure(link_id: str, exc: Exception, *, will_retry: bool) -> None:
    message = str(exc) if isinstance(exc, (AtsError, hiring.HiringError)) else 'Something went wrong on our side.'
    AtsJobLink.objects.filter(pk=link_id).update(
        import_status=AtsJobLink.ImportStatus.QUEUED if will_retry else AtsJobLink.ImportStatus.FAILED,
        import_summary={'error': message[:300], 'will_retry': will_retry})
