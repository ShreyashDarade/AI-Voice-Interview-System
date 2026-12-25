"""What a student's account can do: start a round, repeat one, and see earlier ones. Results come from the interview endpoints."""
from __future__ import annotations

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from api.serializers import LANGUAGE_CHOICES
from api.throttling import WriteScopedThrottle
from core.models import ExperienceLevel, Interview, Resume
from llm import LLMUnavailable
from proctoring.models import Tenant

from . import practice_services
from .models import Invite
from .services import HiringError


class PracticeSerializer(serializers.Serializer):
    role = serializers.CharField(min_length=2, max_length=160)
    description = serializers.CharField(max_length=12000, allow_blank=True, default='')
    experience_level = serializers.ChoiceField(choices=ExperienceLevel.choices, default=ExperienceLevel.FRESHER)
    language = serializers.ChoiceField(choices=LANGUAGE_CHOICES, default='en-US')
    duration_minutes = serializers.IntegerField(min_value=5, max_value=45, default=10)
    coding = serializers.BooleanField(default=False)


def _resume(request) -> Resume | None:
    return Resume.objects.filter(tenant=request.tenant).order_by('-created_at').first()


def _needed_resume(request) -> Resume:
    r = _resume(request)
    if r is None:
        raise HiringError('resume_required', 'Upload your resume first.', 412)
    return r


def _row(inv: Invite) -> dict:
    i = inv.interview
    card = getattr(i, 'scorecard', None) if i else None
    state = 'ready' if i is None or i.status == Interview.Status.PENDING else 'running' if i.status not in Interview.ENDED else 'finished'
    return {'id': str(inv.id), 'round': str(inv.job_id), 'role': inv.job.title, 'language': inv.job.language, 'duration_minutes': inv.job.duration_minutes,
            'experience_level': inv.job.experience_level, 'coding': any(q.exercise for q in inv.job.questions.all()), 'state': state,
            'interview': str(i.id) if i else None, 'overall': card.overall if card else None, 'scoring': card.status if card else None,
            'at': (i.start_time if i else None) or inv.created_at}


class PracticeView(APIView):
    tenant_kinds = (Tenant.Kind.PRACTICE,)
    throttle_classes = [WriteScopedThrottle]
    throttle_scope = 'ai'

    def get(self, request):
        """All rounds, newest first, and the resume that new ones use."""
        rows = Invite.objects.filter(tenant=request.tenant).select_related('job', 'interview__scorecard').prefetch_related('job__questions')[:200]
        r = _resume(request)
        return Response({'rounds': [_row(i) for i in rows], 'resume': r and {'id': str(r.id), 'filename': r.original_filename, 'skills': r.skills[:12]}})

    def post(self, request):
        """Write questions for a role and return the link to the interview room."""
        ser = PracticeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d, resume = ser.validated_data, _needed_resume(request)
        try:
            inv, url = practice_services.draft_round(
                request.tenant, request.user, name=request.tenant.name, role=d['role'], description=d['description'], level=d['experience_level'],
                language=d['language'], minutes=d['duration_minutes'], coding=d['coding'], resume=resume)
        except LLMUnavailable as exc:
            return Response({'error': 'ai_unavailable', 'detail': f'The questions could not be written right now: {exc}.'}, status=503)
        return Response({**_row(inv), 'url': url}, status=201)


class PracticeRoundView(APIView):
    tenant_kinds = (Tenant.Kind.PRACTICE,)

    def _get(self, request, pk):
        return get_object_or_404(Invite.objects.select_related('job', 'interview__scorecard'), pk=pk, tenant=request.tenant)

    def post(self, request, pk):
        """``{"again": true}`` starts the same questions once more; otherwise returns a link to continue this round."""
        inv = self._get(request, pk)
        if request.data.get('again') is True:
            inv, url = practice_services.new_round(inv.job, request.user, name=request.tenant.name, resume=_needed_resume(request))
        else:
            url = practice_services.open_link(inv)
        return Response({**_row(inv), 'url': url}, status=201)

    def delete(self, request, pk):
        """Remove a round that was never started. Finished ones are erased through the interview."""
        inv = self._get(request, pk)
        if inv.interview_id:
            return Response({'error': 'already_started', 'detail': 'Erase the interview instead.'}, status=409)
        job = inv.job
        inv.delete()
        if not job.invites.exists() and not job.interviews.exists():
            job.delete()
        return Response(status=204)
