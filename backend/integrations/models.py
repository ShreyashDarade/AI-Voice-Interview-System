"""An organisation's ATS connections, and which of our jobs and invites correspond to which of theirs."""
from __future__ import annotations

import hashlib
import uuid

from django.conf import settings
from django.db import models


class Provider(models.TextChoices):
    GREENHOUSE = 'greenhouse', 'Greenhouse'
    LEVER = 'lever', 'Lever'
    ASHBY = 'ashby', 'Ashby'


class AtsConnection(models.Model):
    """Disconnecting wipes the credentials but keeps the row, so reconnecting does not invite people a second time."""
    class Status(models.TextChoices):
        CONNECTED = 'connected', 'Connected'
        ERROR = 'error', 'Needs attention'
        DISCONNECTED = 'disconnected', 'Disconnected'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey('proctoring.Tenant', on_delete=models.CASCADE, related_name='ats_connections')
    provider = models.CharField(max_length=12, choices=Provider.choices)
    credentials = models.TextField(blank=True)                    # encrypted JSON (accounts.encryption)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.CONNECTED)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['provider']
        constraints = [models.UniqueConstraint(fields=['tenant', 'provider'], name='ats_connection_tenant_provider_uniq')]


class AtsJobLink(models.Model):
    class ImportStatus(models.TextChoices):
        IDLE = 'idle', 'No import yet'
        QUEUED = 'queued', 'Waiting'
        RUNNING = 'running', 'Importing'
        DONE = 'done', 'Imported'
        FAILED = 'failed', 'Failed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connection = models.ForeignKey(AtsConnection, on_delete=models.CASCADE, related_name='job_links')
    job = models.OneToOneField('hiring.Job', on_delete=models.CASCADE, related_name='ats_link')
    external_job_id = models.CharField(max_length=64)
    external_job_title = models.CharField(max_length=255, blank=True)
    #: The stage candidates are imported from, and how they are invited. Kept for webhook-triggered imports.
    stage_id = models.CharField(max_length=64, blank=True)
    stage_name = models.CharField(max_length=160, blank=True)
    invite_days = models.PositiveSmallIntegerField(default=7)
    send_email = models.BooleanField(default=True)
    auto_import = models.BooleanField(default=False)
    import_status = models.CharField(max_length=8, choices=ImportStatus.choices, default=ImportStatus.IDLE)
    import_summary = models.JSONField(default=dict, blank=True)
    erased = models.JSONField(default=list, blank=True)            # hashes of applications whose data was erased: never invited again by itself
    imported_at = models.DateTimeField(null=True, blank=True)
    imported_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['connection', 'external_job_id'], name='ats_job_link_external_uniq')]


def erased_mark(link: AtsJobLink, application_id: str) -> str:
    return hashlib.sha256(f'{link.pk}:{application_id}'.encode()).hexdigest()[:32]


class AtsCandidateLink(models.Model):
    class PushStatus(models.TextChoices):
        NONE = 'none', 'Nothing to send yet'
        PENDING = 'pending', 'Waiting'
        SENT = 'sent', 'Sent'
        FAILED = 'failed', 'Failed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job_link = models.ForeignKey(AtsJobLink, on_delete=models.CASCADE, related_name='candidates')
    invite = models.OneToOneField('hiring.Invite', on_delete=models.CASCADE, related_name='ats_link')
    external_application_id = models.CharField(max_length=64)
    external_candidate_id = models.CharField(max_length=64)
    push_status = models.CharField(max_length=8, choices=PushStatus.choices, default=PushStatus.NONE)
    push_error = models.CharField(max_length=300, blank=True)
    pushed_fingerprint = models.CharField(max_length=64, blank=True)    # hash of the last note sent; same note is not sent twice
    pushed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [models.UniqueConstraint(fields=['job_link', 'external_application_id'],
                                               name='ats_candidate_link_external_uniq')]
