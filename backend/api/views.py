"""Health, resumes, interviews, reviews and analytics."""
from __future__ import annotations

import re

from django.conf import settings
from django.db import connection
from django.db.models import Avg, Count, Exists, F, OuterRef, Q, Subquery
from django.db.models.functions import TruncDate
from django.http import FileResponse, Http404, HttpResponse
from django.utils import timezone
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.auth import ANY_KIND, API, HasTenant
from accounts.models import Role
from accounts.services import actor, audit
from core import candidate_profile, fairness_report, resume_ingestion
from core.models import CompetencyScore, HumanReview, Interview, Recording, Resume, Scorecard
from hiring import services as hiring
from hiring.models import Invite, Job
from llm import LLMUnavailable
from llm.candidate_feedback import write_letter
from llm.model_factory import ModelFactory
from interview import voice_warm_up
from proctoring import session_runtime
from proctoring import services as proctor
from proctoring.framework.live_warnings import WARNINGS
from resume import ResumeParseError

from .idempotency import idempotent
from .serializers import (CreateInterviewSerializer, InterviewDetailSerializer, InterviewListSerializer, ResumeSerializer,
                          ResumeUploadSerializer, ReviewSerializer)
from .throttling import WriteScopedThrottle


class HealthView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes: list = []


class LiveView(HealthView):
    """The process is up. Restart it when this fails."""

    def get(self, request):
        return Response({'status': 'ok', 'version': settings.APP_VERSION})


class ReadyView(HealthView):
    """This replica can run a proctored voice interview. Stop sending it traffic when this fails."""

    def get(self, request):
        checks = {'vision': session_runtime.is_warm(), 'voice': voice_warm_up.is_warm()}
        try:
            with connection.cursor() as c:
                # a job meant to start at once has no scheduled_at: it waits since it was deferred
                c.execute("SELECT max(orderexecuted), (SELECT count(*) FROM procrastinate_jobs j WHERE j.status = 'todo' AND coalesce(j.scheduled_at, "
                          "(SELECT max(e.at) FROM procrastinate_events e WHERE e.job_id = j.id)) < now() - interval '5 minutes') FROM databasechangelog")
                applied, late = c.fetchone()
            checks |= {'database': True, 'schema': bool(applied)}
            jobs_late = late
        except Exception:                 # noqa: BLE001
            checks |= {'database': False, 'schema': False}
            jobs_late = None
        ok = all(checks.values())
        return Response({'status': 'ok' if ok else 'unavailable', 'checks': checks, 'jobs_late': jobs_late}, status=200 if ok else 503)


class ResumeViewSet(mixins.RetrieveModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    tenant_kinds = ANY_KIND
    serializer_class = ResumeSerializer
    queryset = Resume.objects.none()
    throttle_classes = [WriteScopedThrottle]
    throttle_scope = 'upload'

    def get_queryset(self):
        return Resume.objects.filter(tenant=self.request.tenant)

    def create(self, request):
        ser = ResumeUploadSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            r = resume_ingestion.ingest(ser.validated_data['file'], request.tenant)
        except ResumeParseError as exc:
            code, error = resume_ingestion.error_for(exc)
            return Response({'error': error, 'detail': str(exc)[:300]}, status=code)
        return Response({**ResumeSerializer(r).data, 'duplicates': resume_ingestion.find_duplicates(r)}, status=201)

    def perform_destroy(self, r):
        """A resume that was uploaded and not used for an interview. One that was used is erased with the interview."""
        if r.interviews.exists() or Invite.objects.filter(resume=r).exists():
            raise hiring.HiringError('in_use', 'An interview or an invitation uses this resume. Erase that instead.', 409)
        audit(self.request, 'resume.erased', r)
        hiring.drop_resume(r)

    @action(detail=True, methods=['get'])
    def file(self, request, pk=None):
        r = self.get_object()
        # as plain bytes: a file from a stranger is saved, never opened by the browser
        return FileResponse(r.file.open('rb'), as_attachment=True, filename=r.original_filename, content_type='application/octet-stream')


MAX_REVIEWS = 50


class InterviewViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    tenant_kinds = ANY_KIND
    write_roles = HasTenant.default_write        # actions below narrow or widen this
    throttle_scope = None
    queryset = Interview.objects.none()
    serializer_class = InterviewListSerializer

    def get_queryset(self):
        latest = HumanReview.objects.filter(interview=OuterRef('pk')).order_by('-created_at').values('decision')[:1]
        qs = Interview.objects.filter(tenant=self.request.tenant).select_related('proctor_session', 'scorecard').annotate(
            latest_decision=Subquery(latest))
        if self.action == 'review':
            return qs
        if self.action != 'list':
            return qs.select_related('resume').prefetch_related('turns', 'recordings', 'submissions', 'reviews', 'scorecard__scores')
        p = self.request.query_params
        if p.get('status') in Interview.Status.values:
            qs = qs.filter(status=p['status'])
        if p.get('job'):
            qs = qs.filter(job_id=serializers.UUIDField().run_validation(p['job']))
        if p.get('decision') == 'none':
            qs = qs.filter(latest_decision=None, status__in=Interview.ENDED)
        elif p.get('decision') in HumanReview.Decision.values:
            qs = qs.filter(latest_decision=p['decision'])
        if p.get('verdict') in ('clear', 'review', 'fail'):
            qs = qs.filter(proctor_session__verdict=p['verdict'])
        if q := p.get('q', '').strip():
            qs = qs.filter(Q(candidate_name__icontains=q) | Q(candidate_email__icontains=q))
        if p.get('order') == 'score':
            qs = qs.order_by(F('scorecard__overall').desc(nulls_last=True), '-created_at')
        return qs

    def get_serializer_class(self):
        return InterviewDetailSerializer if self.action == 'retrieve' else InterviewListSerializer

    @idempotent
    def create(self, request):
        """Create an interview without an invite and return the candidate's credentials."""
        ser = CreateInterviewSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d, t = ser.validated_data, request.tenant
        job = Job.objects.filter(pk=d['job'], tenant=t).first() if d['job'] else None
        resume = Resume.objects.filter(pk=d['resume'], tenant=t).first()
        if (d['job'] and job is None) or resume is None:
            return Response({'error': 'not_found', 'detail': 'Unknown job or resume.'}, status=404)
        interview, session = hiring.create_interview(
            tenant=t, job=job, resume=resume, name=d['candidate_name'], email=d['candidate_email'],
            language=d['language'] or (job.language if job else 'en-US'), level=d['experience_level'], minutes=d['duration_minutes'],
            policy=d['policy'], overrides=d['policy_overrides'], accommodations=d['accommodations'], external_ref=d['external_ref'])
        audit(request, 'interview.created', interview)
        return Response({'interview_id': str(interview.id), 'session_id': str(session.id), 'status': interview.status,
                         'voice_ws_path': f'/ws/interview/{interview.id}/', **proctor.issue_credentials(session)}, status=201)

    @action(detail=True, methods=['post'])
    def end(self, request, pk=None):
        """End a running interview now."""
        i = self.get_object()
        s = proctor.terminate_session(i.proctor_session.id, str(request.data.get('reason') or 'ended by the hiring team')[:200],
                                      by=actor(request)[1])
        audit(request, 'interview.ended', i)
        return Response({'state': s.state, 'verdict': s.verdict})

    @action(detail=True, methods=['post'], write_roles=(Role.OWNER, Role.RECRUITER, Role.REVIEWER))
    def review(self, request, pk=None):
        """Record a person's decision. API keys cannot decide."""
        i = self.get_object()
        if i.status not in Interview.ENDED:
            return Response({'error': 'not_finished', 'detail': 'Wait until the interview has ended.'}, status=409)
        if HumanReview.objects.filter(interview=i).count() >= MAX_REVIEWS:
            return Response({'error': 'too_many_reviews', 'detail': f'This interview has {MAX_REVIEWS} reviews already.'}, status=409)
        names = [c['name'] for c in (i.plan or {}).get('competencies', [])]
        ser = ReviewSerializer(data=request.data, context={'competencies': names})
        ser.is_valid(raise_exception=True)
        user, label = actor(request)
        r = ser.save(interview=i, reviewer=user, reviewer_label=label)
        audit(request, 'interview.reviewed', i, decision=r.decision)
        from integrations.result_push_services import queue_result_push
        queue_result_push(i)
        return Response(ReviewSerializer(r).data, status=201)

    @action(detail=True, methods=['post'], throttle_classes=[WriteScopedThrottle], throttle_scope='ai')
    def rescore(self, request, pk=None):
        i = self.get_object()
        if i.status not in Interview.ENDED or not (i.plan or {}).get('competencies'):
            return Response({'error': 'cannot_score', 'detail': 'Only finished interviews with a rubric can be scored.'}, status=409)
        from hiring.tasks import request_scoring
        request_scoring(i)
        audit(request, 'interview.rescored', i)
        return Response({'status': Scorecard.Status.PENDING}, status=202)

    @action(detail=True, methods=['delete'], write_roles=(Role.OWNER, API))
    def erase(self, request, pk=None):
        """Permanently delete the interview and everything it produced, including the resume."""
        i = self.get_object()
        pk = i.pk
        hiring.erase_interview(i)
        audit(request, 'interview.erased', Interview(pk=pk))
        return Response(status=204)


class CandidatesView(APIView):
    """Everyone this organisation has interviewed."""

    def get(self, request):
        return Response(candidate_profile.people(request.tenant, request.query_params.get('q', '').strip()[:100]))


class CandidateProfileView(APIView):
    """``?email=``: one person's interviews, scores, observations with pictures, and resume. DELETE erases all of it."""
    write_roles = (Role.OWNER, API)

    def get(self, request):
        found = candidate_profile.profile(request.tenant, request.query_params.get('email', '').strip())
        if found is None:
            raise Http404
        return Response(found)

    def delete(self, request):
        n = hiring.erase_person(request.tenant, serializers.EmailField().run_validation(request.query_params.get('email')))
        if not n:
            raise Http404
        audit(request, 'candidate.erased', count=n)
        return Response(status=204)


class FeedbackLetterView(APIView):
    """Draft a letter with feedback for the candidate of one interview. Nothing is sent."""
    throttle_classes = [WriteScopedThrottle]
    throttle_scope = 'ai'

    def post(self, request, pk):
        i = Interview.objects.filter(tenant=request.tenant, pk=pk).select_related('job', 'scorecard', 'proctor_session').first()
        card = getattr(i, 'scorecard', None) if i else None
        if i is None:
            raise Http404
        if card is None or card.status != Scorecard.Status.READY:
            return Response({'error': 'not_scored', 'detail': 'Feedback can be written once the interview is scored.'}, status=409)
        noted = i.proctor_session.events.filter(counted=True, kind__in=WARNINGS).values('kind').annotate(n=Count('id'))
        notes = '\n'.join([f'Summary: {card.summary}', *(f'Strength: {s}' for s in card.strengths), *(f'Weaker: {c}' for c in card.concerns),
                           *(f'Question "{a["question"]}": {a["status"]}. {a["why"]}' for a in card.answers),
                           *(f'Observed {n["n"]} times: {WARNINGS[n["kind"]]}' for n in noted)])
        try:
            letter = write_letter(ModelFactory(request.tenant), name=i.candidate_name or 'there', job=i.job.title if i.job else '', notes=notes, language=i.language)
        except LLMUnavailable as exc:
            return Response({'error': 'ai_unavailable', 'detail': f'The letter could not be written right now: {exc}.'}, status=503)
        audit(request, 'interview.feedback_drafted', i)
        return Response(letter)


class RecordingView(APIView):
    """Audio with byte ranges, so players can seek."""
    tenant_kinds = ANY_KIND

    def get(self, request, recording_id):
        r = Recording.objects.filter(pk=recording_id, interview__tenant=request.tenant).first()
        if r is None:
            raise Http404
        size, m = r.file.size, re.fullmatch(r'bytes=(\d*)-(\d*)', request.headers.get('Range', ''))
        headers = {'Accept-Ranges': 'bytes', 'Cache-Control': 'private, no-store'}
        if not m or not any(m.groups()):
            return FileResponse(r.file.open('rb'), content_type='audio/ogg', headers=headers)
        first, last = m.groups()
        start = int(first) if first else max(0, size - int(last))
        end = min(int(last), size - 1) if first and last else size - 1
        if start > end:
            return HttpResponse(status=416, headers={'Content-Range': f'bytes */{size}'})
        end = min(end, start + 2 * 1024 * 1024 - 1)
        with r.file.open('rb') as f:
            f.seek(start)
            body = f.read(end - start + 1)
        return HttpResponse(body, status=206, content_type='audio/ogg', headers={**headers, 'Content-Range': f'bytes {start}-{end}/{size}'})


class AnalyticsView(APIView):
    """Aggregates for the last ``days`` (default 30), optionally for one job."""

    def get(self, request):
        days = serializers.IntegerField(min_value=1, max_value=365).run_validation(request.query_params.get('days', 30))
        since = timezone.now() - timezone.timedelta(days=days)
        inv, itv = (m.objects.filter(tenant=request.tenant, created_at__gte=since) for m in (Invite, Interview))
        if job := request.query_params.get('job'):
            job = serializers.UUIDField().run_validation(job)
            inv, itv = inv.filter(job_id=job), itv.filter(job_id=job)
        ended = itv.filter(status__in=Interview.ENDED)
        latest = HumanReview.objects.filter(interview=OuterRef('pk')).order_by('-created_at')
        decided = ended.annotate(d=Subquery(latest.values('decision')[:1]))
        cards = Scorecard.objects.filter(interview__in=ended, status=Scorecard.Status.READY)
        timed = ended.exclude(start_time=None).aggregate(s=Avg(F('end_time') - F('start_time')))['s']
        return Response({
            'days': days,
            'funnel': {'invited': inv.count(), 'opened': inv.exclude(opened_at=None).count(),
                       'started': itv.exclude(start_time=None).count(), 'completed': itv.filter(status=Interview.Status.COMPLETED).count(),
                       'reviewed': ended.filter(Exists(latest)).count()},
            'waiting_for_review': decided.filter(d=None).count(),
            'decisions': {r['d']: r['n'] for r in decided.exclude(d=None).values('d').annotate(n=Count('pk')).order_by()},
            'integrity': {r['proctor_session__verdict']: r['n'] for r in
                          ended.values('proctor_session__verdict').annotate(n=Count('pk')).order_by()},
            'average_minutes': round(timed.total_seconds() / 60, 1) if timed else None,
            'candidate_rating': ended.aggregate(v=Avg('candidate_rating'), n=Count('candidate_rating')),
            'per_day': [{'date': r['d'], 'interviews': r['n']} for r in
                        ended.annotate(d=TruncDate('end_time')).values('d').annotate(n=Count('pk')).order_by('d')],
            'scores': _histogram(cards),
            'competencies': [{'name': r['competency'], 'average': round(r['a'], 2), 'n': r['n']} for r in
                             CompetencyScore.objects.filter(scorecard__in=cards).exclude(score=None).values('competency')
                             .annotate(a=Avg('score'), n=Count('pk')).order_by('-n', 'competency')[:12]],
        })


class FairnessView(APIView):
    """Selection rates and impact ratios from candidates' voluntary answers."""
    read_roles = (Role.OWNER, API)

    def get(self, request):
        return Response(fairness_report.build(request.tenant))


def _histogram(cards) -> list[dict]:
    bins = [0] * 4                       # 1-2, 2-3, 3-4, 4-5
    for v in cards.exclude(overall=None).values_list('overall', flat=True):
        bins[min(3, int(v) - 1)] += 1
    return [{'range': f'{i + 1}-{i + 2}', 'n': n} for i, n in enumerate(bins)]
