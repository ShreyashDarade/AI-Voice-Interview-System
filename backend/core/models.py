"""Candidates' resumes and the interviews held with them, including everything an interview produces."""
from __future__ import annotations

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class ExperienceLevel(models.TextChoices):
    FRESHER = 'fresher', 'Entry (0-1 years)'
    JUNIOR = 'junior', 'Junior (1-3 years)'
    MID = 'mid', 'Mid-level (3-5 years)'
    SENIOR = 'senior', 'Senior (5-8 years)'
    LEAD = 'lead', 'Lead (8+ years)'


class Resume(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey('proctoring.Tenant', on_delete=models.CASCADE, related_name='resumes')
    file = models.FileField(upload_to='resumes/%Y/%m/')
    original_filename = models.CharField(max_length=255)

    raw_text = models.TextField(blank=True)
    parsed_data = models.JSONField(default=dict, blank=True)
    candidate_name = models.CharField(max_length=255, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    experience_years = models.FloatField(default=0, validators=[MinValueValidator(0), MaxValueValidator(50)])
    skills = models.JSONField(default=list, blank=True)
    education = models.JSONField(default=list, blank=True)
    work_history = models.JSONField(default=list, blank=True)

    parse_schema_version = models.CharField(max_length=10, blank=True)
    parse_confidence = models.FloatField(default=0.0)
    integrity = models.JSONField(default=dict, blank=True)       # flags + risk from the resume integrity checks
    probe_plan = models.JSONField(default=dict, blank=True)      # deterministic interview probe plan
    content_sha256 = models.CharField(max_length=64, blank=True)
    simhash = models.CharField(max_length=16, blank=True)
    retention_until = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['tenant', '-created_at'], name='resume_tenant_idx'),
                   models.Index(fields=['tenant', 'content_sha256'], name='resume_tenant_sha_idx')]

    def __str__(self):
        return self.candidate_name or self.original_filename


class Interview(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        IN_PROGRESS = 'in_progress', 'In progress'
        COMPLETED = 'completed', 'Completed'
        TERMINATED = 'terminated', 'Ended by policy'
        EXPIRED = 'expired', 'Candidate left'

    ENDED = ('completed', 'terminated', 'expired')

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey('proctoring.Tenant', on_delete=models.CASCADE, related_name='interviews')
    job = models.ForeignKey('hiring.Job', null=True, blank=True, on_delete=models.SET_NULL, related_name='interviews')
    resume = models.ForeignKey(Resume, null=True, blank=True, on_delete=models.SET_NULL, related_name='interviews')

    candidate_name = models.CharField(max_length=255, blank=True)
    candidate_email = models.EmailField(blank=True)
    experience_level = models.CharField(max_length=20, choices=ExperienceLevel.choices, default=ExperienceLevel.MID)
    language = models.CharField(max_length=12, default='en-US')
    duration_minutes = models.PositiveSmallIntegerField(default=30)
    #: Immutable snapshot of the rubric and questions this candidate was interviewed with.
    plan = models.JSONField(default=dict, blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    start_time = models.DateTimeField(null=True, blank=True)
    end_time = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(max_length=255, blank=True)
    #: Resumption handle of the voice session (Gemini), so a reconnect continues the same conversation.
    voice_handle = models.TextField(blank=True)
    voice_opens = models.PositiveSmallIntegerField(default=0)      # connections to the interviewer, each of them paid

    candidate_rating = models.PositiveSmallIntegerField(null=True, blank=True)
    candidate_feedback = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['tenant', '-created_at'], name='interview_tenant_idx'),
                   models.Index(fields=['tenant', 'status'], name='interview_tenant_status_idx'),
                   models.Index(fields=['job', 'status'], name='interview_job_status_idx')]

    def start(self):
        if self.status != self.Status.PENDING:
            raise ValidationError(f'Cannot start an interview that is {self.status}')
        self.status, self.start_time = self.Status.IN_PROGRESS, timezone.now()
        self.save(update_fields=['status', 'start_time', 'updated_at'])

    def finish(self, status: str, reason: str = ''):
        if self.status in self.ENDED:
            return
        self.status, self.end_time, self.end_reason = status, timezone.now(), reason[:255]
        self.save(update_fields=['status', 'end_time', 'end_reason', 'updated_at'])

    @property
    def duration_seconds(self) -> float | None:
        if not self.start_time:
            return None
        return ((self.end_time or timezone.now()) - self.start_time).total_seconds()


class TranscriptTurn(models.Model):
    """One uninterrupted stretch of speech. Written while the interview runs, so a crash loses at most one turn."""
    class Speaker(models.TextChoices):
        CANDIDATE = 'candidate', 'Candidate'
        INTERVIEWER = 'interviewer', 'Interviewer'

    id = models.BigAutoField(primary_key=True)
    interview = models.ForeignKey(Interview, on_delete=models.CASCADE, related_name='turns')
    seq = models.PositiveIntegerField()
    speaker = models.CharField(max_length=12, choices=Speaker.choices)
    text = models.TextField()
    offset_ms = models.PositiveIntegerField(default=0)            # from interview start
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['seq']
        constraints = [models.UniqueConstraint(fields=['interview', 'seq'], name='transcript_turn_seq_uniq')]


def recording_path(instance: 'Recording', filename: str) -> str:
    return f'recordings/{instance.interview_id}/{filename}'


class Recording(models.Model):
    """Audio of one connection: candidate on the left channel, interviewer on the right (Ogg Opus)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    interview = models.ForeignKey(Interview, on_delete=models.CASCADE, related_name='recordings')
    file = models.FileField(upload_to=recording_path)
    offset_ms = models.PositiveIntegerField(default=0)
    duration_ms = models.PositiveIntegerField(default=0)
    size = models.PositiveBigIntegerField(default=0)
    sha256 = models.CharField(max_length=64)
    expires_at = models.DateTimeField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['offset_ms']


class CodeSubmission(models.Model):
    """One run of a coding exercise. Tests ran in the candidate's browser, so results inform and do not prove."""
    id = models.BigAutoField(primary_key=True)
    interview = models.ForeignKey(Interview, on_delete=models.CASCADE, related_name='submissions', db_index=False)   # see Meta
    question = models.PositiveIntegerField()                      # index in plan["questions"]
    language = models.CharField(max_length=12)
    code = models.TextField()
    results = models.JSONField(default=dict)                      # {"passed", "total", "output"}
    final = models.BooleanField(default=False)
    offset_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        indexes = [models.Index(fields=['interview', 'id'], name='code_interview_idx')]


class FairnessAnswer(models.Model):
    """Voluntary self-description for the adverse-impact report. Read only as totals (``fairness_report``)."""
    SEX = [('female', 'Female'), ('male', 'Male'), ('other', 'Another')]
    ETHNICITY = [('asian', 'Asian'), ('black', 'Black'), ('hispanic', 'Hispanic or Latino'), ('indigenous', 'Indigenous'),
                 ('pacific', 'Pacific Islander'), ('white', 'White'), ('multiple', 'Two or more'), ('other', 'Another')]
    AGE = [('under40', 'Under 40'), ('40plus', '40 or older')]
    interview = models.OneToOneField(Interview, primary_key=True, on_delete=models.CASCADE, related_name='fairness_answer')
    sex = models.CharField(max_length=12, choices=SEX, blank=True)
    ethnicity = models.CharField(max_length=24, choices=ETHNICITY, blank=True)
    age_band = models.CharField(max_length=8, choices=AGE, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class FairnessRelease(models.Model):
    """The totals a hiring team can see. A new release needs enough new people that nobody can be singled out by comparing two."""
    tenant = models.ForeignKey('proctoring.Tenant', on_delete=models.CASCADE, related_name='+', db_index=False)
    answers = models.PositiveIntegerField()
    last_answer_at = models.DateTimeField()
    totals = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['tenant', '-created_at'], name='fairnessrelease_tenant_idx')]


class Scorecard(models.Model):
    """Rubric scores drafted by a model. Decision support: a person decides (see ``HumanReview``)."""
    class Status(models.TextChoices):
        PENDING = 'pending', 'Scoring'
        READY = 'ready', 'Ready'
        INSUFFICIENT = 'insufficient', 'Not enough speech to score'
        FAILED = 'failed', 'Scoring failed'

    interview = models.OneToOneField(Interview, primary_key=True, on_delete=models.CASCADE, related_name='scorecard')
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    overall = models.FloatField(null=True, blank=True)            # weighted mean of scored competencies, 1-5
    summary = models.TextField(blank=True)
    strengths = models.JSONField(default=list, blank=True)
    concerns = models.JSONField(default=list, blank=True)
    answers = models.JSONField(default=list, blank=True)          # [{question, status: answered|partly|not_answered, why}]
    #: practice interviews only, see llm.practice_coaching; {"error"} when it could not be written
    coaching = models.JSONField(null=True, blank=True)
    model = models.CharField(max_length=80, blank=True)
    prompt_version = models.CharField(max_length=20, blank=True)
    error = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class CompetencyScore(models.Model):
    id = models.BigAutoField(primary_key=True)
    scorecard = models.ForeignKey(Scorecard, on_delete=models.CASCADE, related_name='scores')
    position = models.PositiveSmallIntegerField(default=0)
    competency = models.CharField(max_length=120)
    weight = models.PositiveSmallIntegerField(default=1)
    score = models.PositiveSmallIntegerField(null=True, blank=True)     # 1-5; null = not enough evidence
    rationale = models.TextField(blank=True)
    #: [{"turn": seq, "quote": "..."}] - every quote was matched against that candidate turn before saving.
    evidence = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['position']


class HumanReview(models.Model):
    """A person's decision. Append-only: changing your mind adds a row."""
    class Decision(models.TextChoices):
        ADVANCE = 'advance', 'Advance'
        HOLD = 'hold', 'Hold'
        DECLINE = 'decline', 'Decline'

    id = models.BigAutoField(primary_key=True)
    interview = models.ForeignKey(Interview, on_delete=models.CASCADE, related_name='reviews')
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    reviewer_label = models.CharField(max_length=254)
    decision = models.CharField(max_length=8, choices=Decision.choices)
    #: {"<competency>": 1-5} where the reviewer disagreed with the drafted score.
    score_overrides = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
