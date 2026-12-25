"""What is being hired for, and who has been asked to interview."""
from __future__ import annotations

import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from core.models import ExperienceLevel


class Job(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        OPEN = 'open', 'Open'
        CLOSED = 'closed', 'Closed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey('proctoring.Tenant', on_delete=models.CASCADE, related_name='jobs')
    title = models.CharField(max_length=160)
    department = models.CharField(max_length=120, blank=True)
    location = models.CharField(max_length=120, blank=True)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.DRAFT)
    experience_level = models.CharField(max_length=20, choices=ExperienceLevel.choices, default=ExperienceLevel.MID)
    language = models.CharField(max_length=12, default='en-US')
    duration_minutes = models.PositiveSmallIntegerField(
        default=30, validators=[MinValueValidator(5), MaxValueValidator(90)])
    require_screen_share = models.BooleanField(default=False)
    require_id = models.BooleanField(default=False)
    require_side_camera = models.BooleanField(default=False)       # a phone beside the candidate
    policy_name = models.CharField(max_length=20, default='standard')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['tenant', 'status', '-created_at'], name='job_tenant_status_idx')]

    def __str__(self):
        return self.title


class Competency(models.Model):
    """One thing the interview scores, with what each level looks like."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name='competencies')
    position = models.PositiveSmallIntegerField(default=0)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    weight = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(5)])
    anchors = models.JSONField(default=dict, blank=True)          # {"1": "...", "3": "...", "5": "..."}

    class Meta:
        ordering = ['position']


class JobQuestion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name='questions')
    position = models.PositiveSmallIntegerField(default=0)
    text = models.TextField()
    competency = models.CharField(max_length=120, blank=True)     # name of the competency it probes
    drafted_by_ai = models.BooleanField(default=False)
    #: {"prompt", "function", "starter": {language: code}, "tests": [{"args": [...], "expected": ...}]} for coding questions
    exercise = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ['position']


class Invite(models.Model):
    class Status(models.TextChoices):
        CREATED = 'created', 'Not opened'
        OPENED = 'opened', 'Opened'
        STARTED = 'started', 'Started'
        FINISHED = 'finished', 'Finished'
        REVOKED = 'revoked', 'Revoked'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey('proctoring.Tenant', on_delete=models.CASCADE, related_name='invites')
    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name='invites')
    candidate_name = models.CharField(max_length=255)
    candidate_email = models.EmailField()
    language = models.CharField(max_length=12, blank=True)        # overrides the job's language
    accommodations = models.JSONField(default=list, blank=True)
    external_ref = models.CharField(max_length=128, blank=True)
    token_hash = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.CREATED)
    expires_at = models.DateTimeField()
    starts_at = models.DateTimeField(null=True, blank=True)        # a fixed time; blank means any time before expires_at
    late_minutes = models.PositiveSmallIntegerField(default=15)
    timezone = models.CharField(max_length=64, blank=True)         # of whoever set the time, for e-mails
    resume = models.ForeignKey('core.Resume', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    resume_uploads = models.PositiveSmallIntegerField(default=0)
    interview = models.OneToOneField('core.Interview', null=True, blank=True, on_delete=models.SET_NULL, related_name='invite')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    email_status = models.CharField(max_length=8, blank=True)       # '', queued, sent, failed
    letters = models.PositiveSmallIntegerField(default=0)
    letter_at = models.DateTimeField(null=True, blank=True)
    emailed_at = models.DateTimeField(null=True, blank=True)
    reminded_at = models.DateTimeField(null=True, blank=True)
    opened_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['tenant', '-created_at'], name='invite_tenant_idx'),
                   models.Index(fields=['status', 'expires_at'], name='invite_status_exp_idx')]


class LetterCount(models.Model):
    """Letters sent on one day, by a team ("tenant:<id>") and by a person ("user:<id>"). Belongs to neither, so deleting them changes nothing."""
    who = models.CharField(max_length=64)
    day = models.DateField()
    sent = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['who', 'day'], name='lettercount_who_day_uniq')]
