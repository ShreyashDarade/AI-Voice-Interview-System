"""REST API for proctoring (JSON). Integrator endpoints use API keys, candidate endpoints use session tokens."""
from __future__ import annotations

import logging
import time

from django.conf import settings
from django.http import FileResponse, Http404
from rest_framework import serializers, status
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.auth import ANY_KIND, API, CandidateTokenAuthentication, IsCandidate, owned_session
from accounts.models import Role
from accounts.services import actor, audit
from api.client_ip import request_ip as _ip
from api.throttling import WriteScopedThrottle
from core.models import Interview

from . import session_runtime as rt
from . import services
from .framework.policy import ACCOMMODATIONS, PRESETS
from .models import Evidence, ProctorSession
from .vision.image_decoding import BadFrame, decode_jpeg
from .vision.camera_preflight import assess_readiness

logger = logging.getLogger(__name__)


class CandidateView(APIView):
    authentication_classes = [CandidateTokenAuthentication]
    permission_classes = [IsCandidate]


# --------------------------------------------------------------------------- integrator
class CreateSessionSerializer(serializers.Serializer):
    interview_id = serializers.UUIDField()
    policy = serializers.ChoiceField(choices=sorted(PRESETS), required=False)
    policy_overrides = serializers.DictField(required=False, default=dict)
    accommodations = serializers.ListField(child=serializers.ChoiceField(choices=sorted(ACCOMMODATIONS)),
                                           required=False, default=list)
    external_ref = serializers.CharField(max_length=128, required=False, allow_blank=True, default='')
    reference_image = serializers.ImageField(required=False)


class SessionCollectionView(APIView):
    parser_classes = [JSONParser, MultiPartParser]
    throttle_classes = [WriteScopedThrottle]
    throttle_scope = 'invite'

    def post(self, request):
        ser = CreateSessionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        interview = Interview.objects.filter(pk=d['interview_id'], tenant=request.tenant).first()
        if interview is None:
            return Response({'error': 'interview_not_found'}, status=404)
        if ProctorSession.objects.filter(interview=interview).exists():
            return Response({'error': 'session_exists'}, status=409)
        embedding = None
        if d.get('reference_image') is not None:
            ex = rt.get_extractor()
            if ex is None or not ex.capabilities()['identity']:
                return Response({'error': 'identity_unavailable',
                                 'detail': 'Identity models are not installed on this server.'}, status=422)
            try:
                embedding = embed_reference(ex, d['reference_image'].read())
            except ValueError as exc:
                return Response({'error': 'reference_image_rejected', 'detail': str(exc)}, status=422)
        try:
            s = services.create_session(
                interview=interview, tenant=request.tenant, policy_name=d.get('policy'), overrides=d['policy_overrides'],
                accommodations=d['accommodations'], external_ref=d['external_ref'], reference_embedding=embedding)
        except services.ProctorError as exc:
            return Response({'error': exc.code, 'detail': str(exc)}, status=exc.http_status)
        return Response({'session_id': str(s.id), 'state': s.state, 'policy_fingerprint': s.policy_fingerprint,
                         **services.issue_credentials(s)}, status=status.HTTP_201_CREATED)


def embed_reference(extractor, jpeg: bytes) -> list[float]:
    """Reference photo -> face embedding. The image itself is discarded."""
    import numpy as np
    from .framework.signal_types import Frame
    try:
        img = decode_jpeg(jpeg, target_width=800)
    except BadFrame as exc:
        raise ValueError(str(exc))
    f = extractor.extract(Frame(image=img, ts=time.time(), hints={'want_embedding': True, 'want_objects': False}))
    if f['n_faces'] != 1:
        raise ValueError(f"Reference photo must contain exactly one face (found {f['n_faces']}).")
    if f['embedding'] is None:
        raise ValueError('Could not compute a face embedding from the reference photo.')
    return np.asarray(f['embedding'], dtype=float).round(6).tolist()


class SessionDetailView(APIView):
    write_roles = (Role.OWNER, API)              # the only write is erasing, as in InterviewViewSet.erase

    def get(self, request, session_id):
        s = owned_session(request, session_id)
        return Response({**services.candidate_view(s), 'verdict': s.verdict, 'risk_score': round(s.risk_score, 1),
                         'cumulative_score': round(s.cumulative_score, 1), 'max_action': s.max_action,
                         'external_ref': s.external_ref, 'created_at': s.created_at, 'started_at': s.started_at,
                         'ended_at': s.ended_at, 'termination_reason': s.termination_reason})

    def delete(self, request, session_id):
        """Erase all data of a session (candidate erasure request / retention)."""
        s = owned_session(request, session_id)
        if not s.is_terminal:
            return Response({'error': 'session_active'}, status=409)
        audit(request, 'interview.erased', s.interview)
        from hiring.services import erase_interview
        erase_interview(s.interview)
        return Response(status=204)


class SessionReportView(APIView):
    tenant_kinds = ANY_KIND

    def get(self, request, session_id):
        return Response(services.build_report(owned_session(request, session_id)))


class SessionEventsView(APIView):
    def get(self, request, session_id):
        s = owned_session(request, session_id)
        number = serializers.IntegerField(min_value=0)
        after = number.run_validation(request.query_params.get('after', 0))
        limit = min(number.run_validation(request.query_params.get('limit', 200)), 1000)
        qs = s.events.filter(seq__gt=after).order_by('seq')[:limit]
        return Response({'events': [{'seq': e.seq, 'ts': e.ts, 'kind': e.kind, 'category': e.category,
                                      'severity': e.severity, 'confidence': e.confidence, 'points': e.points,
                                      'counted': e.counted, 'details': e.details, 'hash': e.hash} for e in qs]})


class SessionTerminateView(APIView):
    def post(self, request, session_id):
        s = owned_session(request, session_id)
        reason = str(request.data.get('reason', 'manual'))[:200]
        s = services.terminate_session(s.id, reason, by=actor(request)[1])
        audit(request, 'interview.ended', s.interview)
        return Response({'state': s.state, 'verdict': s.verdict})


class EvidenceDownloadView(APIView):
    tenant_kinds = ANY_KIND

    def get(self, request, session_id, evidence_id):
        s = owned_session(request, session_id)
        e = Evidence.objects.filter(pk=evidence_id, session=s).first()
        if e is None:
            raise Http404
        return FileResponse(e.file.open('rb'), content_type='image/jpeg',
                            headers={'Cache-Control': 'private, no-store', 'X-Content-SHA256': e.sha256})


class PolicyCatalogView(APIView):
    def get(self, request):
        return Response({'presets': {n: f().to_dict() for n, f in PRESETS.items()},
                         'accommodations': {k: {'disables_detectors': list(v['detectors']),
                                                'disables_signals': list(v['kinds'])}
                                            for k, v in ACCOMMODATIONS.items()}})


class CapabilitiesView(APIView):
    def get(self, request):
        from .framework.detector_base import registered
        return Response({**rt.capabilities(), 'detectors': {n: list(c.emits) for n, c in registered().items()}})


# --------------------------------------------------------------------------- candidate
class ConsentView(CandidateView):
    def post(self, request, session_id):
        if request.data.get('accepted') is not True:
            return Response({'error': 'consent_required'}, status=412)
        try:
            s = services.record_consent(session_id, ip=_ip(request))
        except services.ProctorError as exc:
            return Response({'error': exc.code}, status=exc.http_status)
        return Response(services.candidate_view(s))


class PreflightView(CandidateView):
    """Upload one JPEG; get back what to fix (lighting, framing, extra people...)."""
    parser_classes = [MultiPartParser]
    throttle_classes = [WriteScopedThrottle]
    throttle_scope = 'preflight'

    def post(self, request, session_id):
        f = request.FILES.get('frame')
        if f is None or f.size > settings.PROCTOR['MAX_FRAME_BYTES']:
            return Response({'error': 'frame_required'}, status=400)
        ex = rt.get_extractor()
        if ex is None:
            result = {'ready': True, 'issues': ['camera_unavailable'], 'instructions': [], 'metrics': {}}
        else:
            from .framework.signal_types import Frame
            try:
                img = decode_jpeg(f.read())
            except BadFrame as exc:
                return Response({'error': 'bad_frame', 'detail': str(exc)}, status=400)
            feats = ex.extract(Frame(image=img, ts=time.time(), hints={'want_objects': True}))
            result = assess_readiness(feats)
        services.record_preflight(session_id, result)
        return Response(result)


class IdCheckView(CandidateView):
    """Compare a photo of an identity document with the live face and the invited name. Neither picture is stored."""
    parser_classes = [MultiPartParser]
    throttle_classes = [WriteScopedThrottle]
    throttle_scope = 'preflight'

    def post(self, request, session_id):
        from .vision.id_document import check_id_document
        s = ProctorSession.objects.select_related('interview').get(pk=session_id)
        # refused before the pictures are read: nothing of a face is looked at without consent, or once the interview has begun
        if not s.consent_at:
            return Response({'error': 'consent_required', 'detail': 'Agree to the checks first.'}, status=409)
        if s.started_at or s.is_terminal:
            return Response({'error': 'too_late', 'detail': 'The ID check happens before the interview.'}, status=409)
        files = [request.FILES.get(n) for n in ('document', 'face')]
        if any(f is None or f.size > 4_000_000 for f in files):
            return Response({'error': 'two_pictures_required', 'detail': 'Send a picture of the document and one of your face.'}, status=400)
        if not (settings.PROCTOR['ENABLE_IDENTITY'] and services.policy_for(s).require_id):
            return Response({'error': 'not_asked', 'detail': 'This interview does not ask for an identity document.'}, status=409)
        try:
            result = check_id_document(files[0].read(), files[1].read(), s.interview.candidate_name)
        except BadFrame as exc:
            return Response({'error': 'bad_picture', 'detail': str(exc)}, status=400)
        services.record_id_check(session_id, result)
        return Response({k: result.get(k) for k in ('readable', 'problems')} | {'ok': bool(result.get('face_match') and result.get('name_match'))})


class SideCameraLinkView(CandidateView):
    """Link for the phone. The token sits in the fragment, which browsers do not send to servers or logs."""

    def post(self, request, session_id):
        s = ProctorSession.objects.get(pk=session_id)
        return Response({'url': f'{settings.APP_BASE_URL}/side/{session_id}#{services.issue_side_camera_token(s)}',
                         'connected': s.side_camera_at is not None and time.time() - s.side_camera_at.timestamp() < 15})


class StartView(CandidateView):
    def post(self, request, session_id):
        try:
            s = services.start_session(session_id, ip=_ip(request), user_agent=request.META.get('HTTP_USER_AGENT', ''))
        except services.ProctorError as exc:
            return Response({'error': exc.code, 'detail': str(exc)}, status=exc.http_status)
        return Response(services.candidate_view(s))


class CompleteView(CandidateView):
    def post(self, request, session_id):
        s = services.complete_session(session_id)
        return Response({'state': s.state})
