"""Jobs and invites (recruiters), and the public invite endpoints (candidates)."""
from __future__ import annotations

from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.auth import API, HasTenant
from accounts.models import Role
from accounts.services import audit
from api.serializers import (DraftPlanSerializer, InviteCreateSerializer, InviteTimeSerializer, InviteSerializer, JobSerializer, ResumeUploadSerializer)
from api.idempotency import idempotent
from api.throttling import WriteScopedThrottle
from core import resume_ingestion
from core.models import FairnessAnswer, HumanReview, Interview
from llm import LLMUnavailable
from llm.model_factory import ModelFactory
from llm.providers import PROVIDERS
from proctoring import services as proctor
from resume import ResumeParseError

from . import schedule_services as schedule
from . import services
from .models import Invite, Job


MAX_JOBS = 1000


class JobViewSet(viewsets.ModelViewSet):
    throttle_scope = None
    serializer_class = JobSerializer
    queryset = Job.objects.none()

    def get_queryset(self):
        reviewed = HumanReview.objects.filter(interview=OuterRef('pk'))
        waiting = Interview.objects.filter(job=OuterRef('pk'), status__in=Interview.ENDED).filter(~Exists(reviewed))
        qs = Job.objects.filter(tenant=self.request.tenant).prefetch_related('competencies', 'questions').annotate(
            n_invited=Count('invites', distinct=True),
            n_finished=Count('interviews', filter=Q(interviews__status__in=Interview.ENDED), distinct=True),
            n_to_review=_count(waiting))
        wanted = self.request.query_params.get('status')
        if wanted in Job.Status.values:
            qs = qs.filter(status=wanted)
        if q := self.request.query_params.get('q', '').strip()[:100]:
            qs = qs.filter(Q(title__icontains=q) | Q(department__icontains=q) | Q(location__icontains=q))
        return qs

    def perform_create(self, serializer):
        if Job.objects.filter(tenant=self.request.tenant).count() >= MAX_JOBS:
            raise services.HiringError('too_many_jobs', f'There is room for {MAX_JOBS} jobs. Delete some that are closed.', 409)
        user = self.request.user if hasattr(self.request.user, 'email') else None
        job = serializer.save(tenant=self.request.tenant, created_by=user)
        audit(self.request, 'job.created', job, title=job.title)

    def perform_update(self, serializer):
        known = self.request.data.get('updated_at')
        with transaction.atomic():
            job = Job.objects.select_for_update().get(pk=serializer.instance.pk)
            if known and serializers.DateTimeField().run_validation(known) != job.updated_at:
                raise services.HiringError('changed_meanwhile', 'Somebody else has changed this job since you opened it. Load the newer version, then make your changes again.', 409)
            job = serializer.save()
        audit(self.request, 'job.updated', job, fields=sorted(set(self.request.data) & set(serializer.fields)))

    def destroy(self, request, *args, **kwargs):
        job = self.get_object()
        if job.interviews.exists():
            return Response({'error': 'has_interviews', 'detail': 'Close the job instead; it already has interviews.'}, status=409)
        if job.invites.exists() and getattr(request, 'role', None) not in (Role.OWNER, API):
            return Response({'error': 'has_invites', 'detail': 'People were invited to this job, and deleting it erases their data. Ask an owner to do that, or close the job.'}, status=403)
        audit(request, 'job.deleted', job, title=job.title)
        for inv in job.invites.select_related('resume'):
            services.erase_invite(inv)                  # with the resumes of people who never began
        job.delete()
        return Response(status=204)

    @action(detail=False, methods=['post'], throttle_classes=[WriteScopedThrottle], throttle_scope='ai')
    def draft(self, request):
        """Draft competencies and questions from a job description. Nothing is saved."""
        from llm.rubric_drafting import draft_plan
        services.require_ai(request.tenant)
        ser = DraftPlanSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        try:
            return Response(draft_plan(ModelFactory(request.tenant), title=d['title'], description=d['description'], level=d['experience_level'],
                                       minutes=d['duration_minutes'], language=d['language']))
        except LLMUnavailable as exc:
            return Response({'error': 'ai_unavailable', 'detail': f'Drafting is not available right now: {exc}.'}, status=503)

    @action(detail=False, methods=['post'], url_path='draft-exercise', throttle_classes=[WriteScopedThrottle], throttle_scope='ai')
    def draft_exercise(self, request):
        """Draft one coding exercise with tests. Nothing is saved."""
        from llm.exercise_drafting import draft_exercise
        services.require_ai(request.tenant)
        ser = DraftExerciseSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        try:
            return Response(draft_exercise(ModelFactory(request.tenant), title=d['title'], description=d['description'],
                                           level=d['experience_level'], language=d['language']))
        except LLMUnavailable as exc:
            return Response({'error': 'ai_unavailable', 'detail': f'Drafting is not available right now: {exc}.'}, status=503)


class DraftExerciseSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=160)
    description = serializers.CharField(max_length=12000, allow_blank=True, default='')
    experience_level = serializers.CharField(max_length=20, default='mid')
    language = serializers.CharField(max_length=12, default='en-US')


def _voice_providers(tenant, interview) -> str:
    """Everyone who may receive the candidate's voice: "Google Gemini, or OpenAI when that is not available"."""
    try:
        ids = (interview.plan or {}).get('voice_providers') if interview else [v.provider for v in ModelFactory(tenant).voices()]
    except LLMUnavailable:
        ids = []
    first, *others = [PROVIDERS[i].label for i in dict.fromkeys(ids or []) if i in PROVIDERS] or ['']
    return first + (f", or {' or '.join(others)} when that is not available" if others else '')


def _count(qs):
    from django.db.models import IntegerField, Subquery
    from django.db.models.functions import Coalesce
    return Coalesce(Subquery(qs.order_by().values('job').annotate(n=Count('pk')).values('n'), output_field=IntegerField()), 0)


class InviteViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    serializer_class = InviteSerializer
    queryset = Invite.objects.none()
    throttle_classes = [WriteScopedThrottle]
    throttle_scope = 'invite'

    @property
    def write_roles(self):
        return (Role.OWNER, API) if self.action == 'destroy' else HasTenant.default_write

    def perform_destroy(self, inv):
        """Erase somebody who never began: name, address and resume."""
        audit(self.request, 'invite.erased', inv)
        services.erase_invite(inv)

    def get_queryset(self):
        qs = Invite.objects.filter(tenant=self.request.tenant).select_related('job', 'interview')
        if job := self.request.query_params.get('job'):
            qs = qs.filter(job_id=serializers.UUIDField().run_validation(job))
        if q := self.request.query_params.get('q', '').strip():
            qs = qs.filter(Q(candidate_name__icontains=q) | Q(candidate_email__icontains=q))
        return qs

    @idempotent
    def create(self, request):
        """Returns the invite and its link. The link is shown only once."""
        ser = InviteCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        job = Job.objects.filter(pk=d['job'], tenant=request.tenant).first()
        if job is None:
            return Response({'error': 'job_not_found'}, status=404)
        user = request.user if hasattr(request.user, 'email') else None
        inv, url = services.create_invite(
            job, name=d['candidate_name'], email=d['candidate_email'], days=d['expires_in_days'], user=user, language=d['language'],
            accommodations=d['accommodations'], external_ref=d['external_ref'], send_email=d['send_email'],
            starts_at=d['starts_at'], late_minutes=d['late_minutes'], timezone_name=d['timezone'])
        audit(request, 'invite.created', inv)                 # the log outlives the candidate's data, so it names nobody
        return Response({**InviteSerializer(inv).data, 'url': url}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def renew(self, request, pk=None):
        inv = self.get_object()
        url = services.renew_invite(inv, days=7)
        audit(request, 'invite.renewed', inv)
        return Response({**InviteSerializer(inv).data, 'url': url})

    @action(detail=True, methods=['post'])
    def reschedule(self, request, pk=None):
        """Set another time, or remove it with ``{"starts_at": null}``. The link stays valid."""
        ser = InviteTimeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        inv, told = services.reschedule(self.get_object(), starts_at=d['starts_at'], late_minutes=d['late_minutes'], timezone_name=d['timezone'], days=d['expires_in_days'])
        audit(request, 'invite.rescheduled', inv, starts_at=inv.starts_at and inv.starts_at.isoformat())
        return Response({**InviteSerializer(inv).data, 'candidate_told': told})

    @action(detail=True, methods=['post'])
    def revoke(self, request, pk=None):
        inv = services.revoke(self.get_object())
        audit(request, 'invite.revoked', inv)
        return Response(InviteSerializer(inv).data)


# --------------------------------------------------------------------------- candidate
class CandidateView(APIView):
    """The secret link is the credential."""
    authentication_classes: list = []
    permission_classes = [AllowAny]


class CandidateInviteView(CandidateView):
    def get(self, request, token):
        inv = services.find_invite(token)
        if inv.opened_at is None:
            # in one step, so that a withdrawal of the same moment stays
            Invite.objects.filter(pk=inv.pk, status=Invite.Status.CREATED).update(opened_at=timezone.now(), status=Invite.Status.OPENED)
        job, interview = inv.job, inv.interview
        session = interview.proctor_session if interview else None
        policy = proctor.policy_for(session) if session else None
        from django.conf import settings
        from interview.interviewer_prompts import LANGUAGES
        lang = inv.language or job.language
        return Response({
            'organisation': inv.tenant.name, 'practice': inv.tenant.kind == inv.tenant.Kind.PRACTICE,
            'interview': str(interview.id) if interview else None, 'job': {'title': job.title, 'department': job.department, 'location': job.location},
            'candidate_name': inv.candidate_name, 'duration_minutes': job.duration_minutes, 'language': LANGUAGES.get(lang, lang),
            'resume': inv.resume and {'filename': inv.resume.original_filename},
            'require_screen_share': policy.require_screen_share if policy else job.require_screen_share,
            'require_id': policy.require_id if policy else job.require_id and settings.PROCTOR['ENABLE_IDENTITY'],
            'require_side_camera': policy.require_side_camera if policy else job.require_side_camera,
            'starts_at': inv.starts_at, 'opens_at': inv.starts_at and schedule.door_opens(inv.starts_at), 'late_minutes': inv.late_minutes, 'server_time': timezone.now(),
            'expires_at': inv.expires_at, 'status': interview.status if interview else 'not_started',
            'accommodations': inv.accommodations, 'recording': settings.RECORDING_ENABLED,
            'retention': {'evidence_days': settings.PROCTOR['EVIDENCE_RETENTION_DAYS'],
                          'interview_days': inv.tenant.evidence_retention_days or settings.PROCTOR['SESSION_RETENTION_DAYS']},
            # the consent text names who receives the voice; the choice is fixed when the interview is created
            'voice_provider': _voice_providers(inv.tenant, interview),
            'consent_version': settings.PROCTOR['CONSENT_VERSION']})


class CandidateCalendarView(CandidateView):
    """The appointment as a calendar file."""

    def get(self, request, token):
        inv = services.find_invite(token)
        if inv.starts_at is None:
            return Response({'error': 'no_fixed_time', 'detail': 'This interview can be held at any time.'}, status=404)
        body = schedule.calendar_file(uid=f'{inv.id}@ai-voice-interview', title=f'Interview: {inv.job.title}, {inv.tenant.name}', starts_at=inv.starts_at,
                                      minutes=inv.job.duration_minutes, description=f'Open this link up to {schedule.DOOR_MINUTES} minutes before: {services.invite_url(token)}')
        return HttpResponse(body, content_type='text/calendar; charset=utf-8', headers={'Content-Disposition': 'attachment; filename="interview.ics"', 'Cache-Control': 'no-store'})


class CandidateResumeView(CandidateView):
    throttle_classes = [WriteScopedThrottle]
    throttle_scope = 'upload'

    def post(self, request, token):
        inv = services.find_invite(token)
        ser = ResumeUploadSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        services.count_resume_upload(inv)
        try:
            resume = resume_ingestion.ingest(ser.validated_data['file'], inv.tenant)
        except ResumeParseError as exc:
            code, error = resume_ingestion.error_for(exc)
            return Response({'error': error, 'detail': str(exc)[:300]}, status=code)
        services.attach_resume(inv, resume)
        # integrity flags are for the hiring team, not shown to the candidate
        return Response({'filename': resume.original_filename, 'skills': resume.skills[:12],
                         'experience_years': resume.experience_years}, status=201)


class CandidateBeginView(CandidateView):
    """Create (or rejoin) the interview and return short-lived credentials for the browser."""

    def post(self, request, token):
        interview, session = services.begin(token)
        Invite.objects.filter(interview=interview).exclude(status=Invite.Status.REVOKED).update(status=Invite.Status.STARTED)
        return Response({'interview_id': str(interview.id), 'session_id': str(session.id), 'state': session.state,
                         'consented': session.consent_at is not None, 'voice_ws_path': f'/ws/interview/{interview.id}/',
                         **proctor.issue_credentials(session)})


class CandidateFeedbackView(CandidateView):
    def post(self, request, token):
        inv = services.find_invite(token)
        if inv.interview is None or inv.interview.status not in Interview.ENDED:
            return Response({'error': 'not_finished'}, status=409)
        rating = serializers.IntegerField(min_value=1, max_value=5).run_validation(request.data.get('rating'))
        text = serializers.CharField(max_length=2000, allow_blank=True).run_validation(request.data.get('feedback', ''))
        Interview.objects.filter(pk=inv.interview_id).update(candidate_rating=rating, candidate_feedback=text)
        return Response(status=204)


class CandidateFairnessView(CandidateView):
    """Voluntary answers for the adverse-impact report. Nobody can look them up for one person."""

    def post(self, request, token):
        inv = services.find_invite(token)
        if inv.interview is None or inv.interview.status not in Interview.ENDED:
            return Response({'error': 'not_finished'}, status=409)
        values = {}
        for name in ('sex', 'ethnicity', 'age_band'):
            choices = FairnessAnswer._meta.get_field(name).choices
            values[name] = serializers.ChoiceField(choices=choices, allow_blank=True).run_validation(request.data.get(name, ''))
        if any(values.values()):
            FairnessAnswer.objects.update_or_create(interview=inv.interview, defaults=values)
        return Response(status=204)
