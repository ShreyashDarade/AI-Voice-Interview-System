import json
import re

from django.conf import settings
from django.db import transaction
from rest_framework import serializers

from core.models import (CodeSubmission, CompetencyScore, ExperienceLevel, HumanReview, Interview, Recording, Resume, Scorecard, TranscriptTurn)
from hiring import services as hiring
from hiring.models import Competency, Invite, Job, JobQuestion
from interview.interviewer_prompts import LANGUAGES
from proctoring.framework.policy import ACCOMMODATIONS, PRESETS

class NameField(serializers.CharField):
    """A name or title. It appears in letters sent from this server's address, so it is one line and holds no web address. Companies and jobs may
    be called "Booking.com" or "ASP.NET developer"; for ``person`` that is not a name."""

    def __init__(self, person: bool = False, **kwargs):
        self.person = person
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        text = ' '.join(super().to_internal_value(data).split())
        if re.search(r'://|\bwww\.|\w\.\w{2,}/', text, re.I) or self.person and hiring.has_address(text):
            raise serializers.ValidationError('Write a name without a web address.')
        return text


LANGUAGE_CHOICES = sorted(LANGUAGES.items(), key=lambda kv: kv[1])


# --- resumes ---------------------------------------------------------------------------
class ResumeUploadSerializer(serializers.Serializer):
    """Size only; the resume engine decides the type from the content and explains what it cannot read."""
    file = serializers.FileField()

    def validate_file(self, f):
        if f.size > settings.MAX_RESUME_SIZE_MB * 1024 * 1024:
            raise serializers.ValidationError(f'The file is larger than {settings.MAX_RESUME_SIZE_MB} MB.')
        return f


class ResumeSerializer(serializers.ModelSerializer):
    parsed = serializers.SerializerMethodField()

    class Meta:
        model = Resume
        fields = ['id', 'original_filename', 'candidate_name', 'email', 'phone', 'experience_years', 'skills', 'education',
                  'work_history', 'parse_confidence', 'integrity', 'probe_plan', 'parsed', 'created_at']

    def get_parsed(self, r) -> dict:
        return (r.parsed_data or {}).get('engine', {})


# --- jobs --------------------------------------------------------------------------------
class CompetencySerializer(serializers.ModelSerializer):
    class Meta:
        model = Competency
        fields = ['name', 'description', 'weight', 'anchors']
        extra_kwargs = {'description': {'max_length': 2000}}

    def validate_anchors(self, v):
        if not isinstance(v, dict) or not set(v) <= {'1', '2', '3', '4', '5'} or not all(isinstance(x, str) and len(x) <= 500 for x in v.values()):
            raise serializers.ValidationError('Anchors map levels "1" to "5" to short descriptions.')
        return v


class JobQuestionSerializer(serializers.ModelSerializer):
    class Meta:
        model = JobQuestion
        fields = ['text', 'competency', 'drafted_by_ai', 'exercise']
        extra_kwargs = {'text': {'max_length': 2000}}

    def validate_exercise(self, v):
        if v is None:
            return v
        ok = (isinstance(v, dict) and isinstance(v.get('prompt'), str) and 0 < len(v['prompt']) <= 4000
              and re.fullmatch(r'[A-Za-z_]\w{0,60}', str(v.get('function', '')))
              and isinstance(v.get('starter'), dict) and set(v['starter']) <= {'python', 'javascript'} and v['starter']
              and all(isinstance(c, str) and len(c) <= 4000 for c in v['starter'].values())
              and isinstance(v.get('tests'), list) and 1 <= len(v['tests']) <= 20
              and all(isinstance(t, dict) and isinstance(t.get('args'), list) and 'expected' in t for t in v['tests'])
              and len(json.dumps(v['tests'])) <= 20_000)
        if not ok:
            raise serializers.ValidationError('An exercise needs a task, a function name, starter code and 1 to 20 tests of at most 20,000 characters together.')
        return {**{k: v[k] for k in ('prompt', 'function', 'starter')}, 'tests': [{'args': t['args'], 'expected': t['expected']} for t in v['tests']]}


class JobSerializer(serializers.ModelSerializer):
    title = NameField(max_length=160)
    competencies = CompetencySerializer(many=True, required=False)
    questions = JobQuestionSerializer(many=True, required=False)
    policy_name = serializers.ChoiceField(choices=sorted(PRESETS), required=False)
    language = serializers.ChoiceField(choices=LANGUAGE_CHOICES, required=False)
    counts = serializers.SerializerMethodField()

    class Meta:
        model = Job
        fields = ['id', 'title', 'department', 'location', 'description', 'status', 'experience_level', 'language',
                  'duration_minutes', 'require_screen_share', 'require_id', 'require_side_camera', 'policy_name', 'competencies', 'questions',
                  'counts', 'created_at', 'updated_at']
        extra_kwargs = {'description': {'max_length': 12000}}

    def get_counts(self, job) -> dict:
        return {k: getattr(job, f'n_{k}', None) for k in ('invited', 'finished', 'to_review')}

    def validate_competencies(self, v):
        names = [c['name'].strip().casefold() for c in v]
        if len(names) != len(set(names)):
            raise serializers.ValidationError('Competency names must be unique.')
        if len(v) > 10:
            raise serializers.ValidationError('Use at most 10 competencies.')
        return v

    def validate_questions(self, v):
        if len(v) > 30:
            raise serializers.ValidationError('Use at most 30 questions.')
        return v

    @transaction.atomic
    def create(self, data):
        plan = data.pop('competencies', None), data.pop('questions', None)
        job = super().create(data)
        hiring.set_plan(job, *plan)
        return job

    @transaction.atomic
    def update(self, job, data):
        plan = data.pop('competencies', None), data.pop('questions', None)
        job = super().update(job, data)
        hiring.set_plan(job, *plan)
        return Job.objects.get(pk=job.pk)


class DraftPlanSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=160)
    description = serializers.CharField(max_length=12000, allow_blank=True, default='')
    experience_level = serializers.ChoiceField(choices=ExperienceLevel.choices, default=ExperienceLevel.MID)
    duration_minutes = serializers.IntegerField(min_value=5, max_value=90, default=30)
    language = serializers.ChoiceField(choices=LANGUAGE_CHOICES, default='en-US')


# --- invites -------------------------------------------------------------------------------
class InviteSerializer(serializers.ModelSerializer):
    job_title = serializers.CharField(source='job.title', read_only=True)
    expired = serializers.SerializerMethodField()
    begun = serializers.SerializerMethodField()

    class Meta:
        model = Invite
        fields = ['id', 'job', 'job_title', 'candidate_name', 'candidate_email', 'language', 'accommodations', 'external_ref',
                  'status', 'expired', 'expires_at', 'starts_at', 'late_minutes', 'timezone', 'interview', 'begun', 'email_status', 'emailed_at', 'opened_at', 'created_at']

    def get_begun(self, inv) -> bool:
        """False for somebody who agreed and then never got past the camera check: their invitation can still be changed."""
        return inv.interview_id is not None and inv.interview.status != Interview.Status.PENDING

    def get_expired(self, inv) -> bool:
        from django.utils import timezone
        return inv.interview_id is None and inv.expires_at < timezone.now()


class InviteTimeSerializer(serializers.Serializer):
    starts_at = serializers.DateTimeField(allow_null=True, default=None)
    late_minutes = serializers.IntegerField(min_value=0, max_value=120, default=15)
    timezone = serializers.CharField(max_length=64, allow_blank=True, default='')
    expires_in_days = serializers.IntegerField(min_value=1, max_value=60, default=7)

    def validate_starts_at(self, v):
        from django.utils import timezone
        if v is not None and not timezone.now() < v < timezone.now() + timezone.timedelta(days=180):
            raise serializers.ValidationError('Choose a time in the future, at most 180 days ahead.')
        return v

    def validate_timezone(self, v):
        from hiring.schedule_services import zone
        if v and str(zone(v)) != v:
            raise serializers.ValidationError('Unknown time zone.')
        return v


class InviteCreateSerializer(InviteTimeSerializer):
    job = serializers.UUIDField()
    candidate_name = NameField(max_length=80, person=True)
    candidate_email = serializers.EmailField()
    language = serializers.ChoiceField(choices=LANGUAGE_CHOICES, required=False, allow_blank=True, default='')
    accommodations = serializers.ListField(child=serializers.ChoiceField(choices=sorted(ACCOMMODATIONS)), default=list)
    external_ref = serializers.CharField(max_length=128, allow_blank=True, default='')
    send_email = serializers.BooleanField(default=True)


# --- interviews ------------------------------------------------------------------------------
class CreateInterviewSerializer(serializers.Serializer):
    """For integrators that run their own candidate flow."""
    job = serializers.UUIDField(required=False, allow_null=True, default=None)
    resume = serializers.UUIDField()
    candidate_name = serializers.CharField(max_length=255, allow_blank=True, default='')
    candidate_email = serializers.EmailField(allow_blank=True, default='')
    experience_level = serializers.ChoiceField(choices=ExperienceLevel.choices, required=False, allow_blank=True, default='')
    language = serializers.ChoiceField(choices=LANGUAGE_CHOICES, required=False, allow_blank=True, default='')
    duration_minutes = serializers.IntegerField(min_value=5, max_value=90, required=False, allow_null=True, default=None)
    policy = serializers.ChoiceField(choices=sorted(PRESETS), required=False, allow_null=True, default=None)
    policy_overrides = serializers.DictField(default=dict)
    accommodations = serializers.ListField(child=serializers.ChoiceField(choices=sorted(ACCOMMODATIONS)), default=list)
    external_ref = serializers.CharField(max_length=128, allow_blank=True, default='')


class CompetencyScoreSerializer(serializers.ModelSerializer):
    class Meta:
        model = CompetencyScore
        fields = ['competency', 'weight', 'score', 'rationale', 'evidence']


class ScorecardSerializer(serializers.ModelSerializer):
    scores = CompetencyScoreSerializer(many=True, read_only=True)

    class Meta:
        model = Scorecard
        fields = ['status', 'overall', 'summary', 'strengths', 'concerns', 'answers', 'coaching', 'model', 'prompt_version', 'error', 'scores', 'updated_at']


class ReviewSerializer(serializers.ModelSerializer):
    class Meta:
        model = HumanReview
        fields = ['id', 'reviewer_label', 'decision', 'score_overrides', 'notes', 'created_at']
        extra_kwargs = {'notes': {'max_length': 5000}}
        read_only_fields = ['id', 'reviewer_label', 'created_at']

    def validate_score_overrides(self, v):
        if not isinstance(v, dict) or not all(isinstance(s, int) and 1 <= s <= 5 for s in v.values()):
            raise serializers.ValidationError('Overrides map competency names to 1-5.')
        unknown = set(v) - set(self.context.get('competencies', []))
        if unknown:
            raise serializers.ValidationError(f'Not in this rubric: {sorted(unknown)}')
        return v


class TurnSerializer(serializers.ModelSerializer):
    class Meta:
        model = TranscriptTurn
        fields = ['seq', 'speaker', 'text', 'offset_ms']


class RecordingSerializer(serializers.ModelSerializer):
    class Meta:
        model = Recording
        fields = ['id', 'offset_ms', 'duration_ms', 'size', 'sha256', 'expires_at']


class CodeSubmissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = CodeSubmission
        fields = ['question', 'language', 'code', 'results', 'final', 'offset_ms']


class InterviewListSerializer(serializers.ModelSerializer):
    job_title = serializers.SerializerMethodField()
    session = serializers.SerializerMethodField()
    overall = serializers.SerializerMethodField()
    scoring = serializers.SerializerMethodField()
    external_ref = serializers.CharField(source='proctor_session.external_ref', read_only=True, default='')
    decision = serializers.CharField(source='latest_decision', read_only=True, allow_null=True, default=None)

    class Meta:
        model = Interview
        fields = ['id', 'job', 'job_title', 'candidate_name', 'candidate_email', 'external_ref', 'experience_level', 'language', 'status',
                  'start_time', 'end_time', 'duration_seconds', 'end_reason', 'session', 'overall', 'scoring', 'decision', 'created_at']

    duration_seconds = serializers.FloatField(read_only=True, allow_null=True)

    def get_job_title(self, i) -> str:
        return ((i.plan or {}).get('job') or {}).get('title', '')

    def get_session(self, i) -> dict | None:
        s = getattr(i, 'proctor_session', None)
        return s and {'id': str(s.id), 'state': s.state, 'verdict': s.verdict, 'risk_score': round(s.cumulative_score, 1),
                      'strikes': s.strikes, 'video_coverage': s.video_coverage}

    def get_overall(self, i) -> float | None:
        card = getattr(i, 'scorecard', None)
        return card.overall if card else None

    def get_scoring(self, i) -> str | None:
        card = getattr(i, 'scorecard', None)
        return card.status if card else None


class InterviewDetailSerializer(InterviewListSerializer):
    scorecard = serializers.SerializerMethodField()
    reviews = ReviewSerializer(many=True, read_only=True)
    turns = TurnSerializer(many=True, read_only=True)
    recordings = RecordingSerializer(many=True, read_only=True)
    submissions = CodeSubmissionSerializer(many=True, read_only=True)
    resume = ResumeSerializer(read_only=True)

    class Meta(InterviewListSerializer.Meta):
        fields = InterviewListSerializer.Meta.fields + ['plan', 'scorecard', 'reviews', 'turns', 'recordings', 'submissions', 'resume',
                                                        'candidate_rating', 'candidate_feedback']

    def get_scorecard(self, i) -> dict | None:
        card = getattr(i, 'scorecard', None)
        return ScorecardSerializer(card).data if card else None
