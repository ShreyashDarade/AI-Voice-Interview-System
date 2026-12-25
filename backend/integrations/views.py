"""REST endpoints under /api/integrations/. Connecting is for owners; importing is for owners and recruiters."""
from __future__ import annotations

from dataclasses import asdict

from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework import generics, serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.recent_login import require_recent_login
from accounts.models import Role
from accounts.services import audit
from api.throttling import PrincipalThrottle, WriteScopedThrottle

from . import connection_services, import_services, result_push_services, webhook_receiver
from .ats_errors import AtsRejected
from .models import AtsCandidateLink, AtsConnection, AtsJobLink, Provider
from .serializers import CandidateImportSerializer, CandidateLinkSerializer, JobImportSerializer, JobLinkSerializer

RECRUITING = (Role.OWNER, Role.RECRUITER)
#: The API root that vendors can reach: the same origin as the web app (the proxy forwards /api).
WEBHOOK_PATH = '/api/integrations/webhooks/'


def _user(request):
    return request.user if hasattr(request.user, 'email') else None


def _provider_state(provider: str, conn: AtsConnection | None, show_webhook: bool) -> dict:
    cls = connection_services.ADAPTERS[provider]
    connected = conn is not None and conn.status != AtsConnection.Status.DISCONNECTED
    has_secret = False
    if connected:
        try:
            has_secret = bool(connection_services.credentials_of(conn).get('webhook_secret'))
        except AtsRejected:
            pass
    return {'provider': provider, 'name': cls.name, 'connected': connected,
            'status': conn.status if conn else AtsConnection.Status.DISCONNECTED,
            'last_sync_at': conn.last_sync_at if conn else None, 'last_error': conn.last_error if conn else '',
            'has_webhook_secret': has_secret,
            'webhook_url': f'{settings.APP_BASE_URL}{WEBHOOK_PATH}{conn.id}/' if connected and show_webhook else None,
            'fields': [asdict(f) for f in cls.fields]}


class ProviderListView(APIView):
    read_roles = RECRUITING

    def get(self, request):
        found = {c.provider: c for c in AtsConnection.objects.filter(tenant=request.tenant)}
        return Response({'providers': [_provider_state(p, found.get(p), request.role == Role.OWNER) for p in Provider.values]})


class ConnectionView(APIView):
    read_roles = write_roles = (Role.OWNER,)
    throttle_classes = [WriteScopedThrottle]
    throttle_scope = 'invite'

    def put(self, request, provider):
        """Connect, or replace the credentials. They are checked with the vendor before they are stored."""
        if not isinstance(request.data, dict):
            raise serializers.ValidationError('Send a JSON object.')
        require_recent_login(request)
        conn = connection_services.connect(request.tenant, provider, request.data)
        audit(request, 'ats.connected', conn, provider=provider)
        return Response(_provider_state(provider, conn, True))

    def delete(self, request, provider):
        conn = connection_services.get_connection(request.tenant, provider)
        connection_services.disconnect(conn)
        audit(request, 'ats.disconnected', conn, provider=provider)
        return Response(status=204)


class RecruitingView(APIView):
    """These read candidates' personal data from the ATS, so reviewers and API keys are not let in."""
    read_roles = write_roles = RECRUITING
    # reads are limited too: most of them call the vendor
    throttle_classes = [PrincipalThrottle, WriteScopedThrottle]
    throttle_scope = 'invite'

    def job_link(self, request, pk) -> AtsJobLink:
        link = AtsJobLink.objects.select_related('connection', 'job').filter(pk=pk, connection__tenant=request.tenant).first()
        if link is None:
            raise AtsRejected('Not found.', 'not_found', 404)
        return link


class VendorJobsView(RecruitingView):
    def get(self, request, provider):
        conn = connection_services.get_connection(request.tenant, provider)
        with connection_services.using(conn) as adapter:
            jobs = adapter.list_open_jobs()
        links = {x.external_job_id: x for x in AtsJobLink.objects.filter(connection=conn)}
        return Response({'results': [
            {'id': j.id, 'title': j.title, 'job': str(links[j.id].job_id) if j.id in links else None,
             'job_link': str(links[j.id].id) if j.id in links else None} for j in jobs]})

    @extend_schema(request=JobImportSerializer)
    def post(self, request, provider):
        """Import one of their jobs as a draft job."""
        ser = JobImportSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        conn = connection_services.get_connection(request.tenant, provider)
        link, created = import_services.import_job(conn, ser.validated_data['external_job_id'], _user(request))
        if created:
            audit(request, 'ats.job_imported', link.job, provider=provider, external_job_id=link.external_job_id)
        return Response(JobLinkSerializer(link).data, status=201 if created else 200)


class JobLinkListView(generics.ListAPIView):
    read_roles = RECRUITING
    serializer_class = JobLinkSerializer
    queryset = AtsJobLink.objects.none()

    def get_queryset(self):
        qs = AtsJobLink.objects.filter(connection__tenant=self.request.tenant).select_related('connection', 'job')
        if job := self.request.query_params.get('job'):
            qs = qs.filter(job_id=serializers.UUIDField().run_validation(job))
        return qs


class JobLinkDetailView(RecruitingView):
    def get(self, request, pk):
        return Response(JobLinkSerializer(self.job_link(request, pk)).data)


class StagesView(RecruitingView):
    def get(self, request, pk):
        link = self.job_link(request, pk)
        with connection_services.using(link.connection) as adapter:
            stages = adapter.list_stages(link.external_job_id)
        return Response({'results': [asdict(s) for s in stages]})


class CandidatePreviewView(RecruitingView):
    def get(self, request, pk):
        """Who is in a stage now, and who has already been invited. Nothing is created."""
        link = self.job_link(request, pk)
        stage_id = serializers.RegexField(r'^[A-Za-z0-9_-]{1,64}$').run_validation(
            request.query_params.get('stage_id', serializers.empty))
        with connection_services.using(link.connection) as adapter:
            people = adapter.list_candidates(link.external_job_id, stage_id)
        invited = set(link.candidates.values_list('external_application_id', flat=True))
        return Response({'results': [{'application_id': p.application_id, 'name': p.name, 'email': p.email,
                                      'already_invited': p.application_id in invited} for p in people]})


class CandidateImportView(RecruitingView):
    @extend_schema(request=CandidateImportSerializer)
    def post(self, request, pk):
        """Queue the import of everyone in a stage. Poll the job link for the outcome."""
        link = self.job_link(request, pk)
        ser = CandidateImportSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        import_services.request_candidate_import(
            link, stage_id=d['stage_id'], days=d['expires_in_days'], send_email=d['send_email'],
            auto_import=d['auto_import'], user=_user(request))
        audit(request, 'ats.candidates_import_requested', link.job, provider=link.connection.provider, stage_id=d['stage_id'])
        return Response(JobLinkSerializer(self.job_link(request, pk)).data, status=202)


class CandidateLinkListView(generics.ListAPIView):
    read_roles = RECRUITING
    serializer_class = CandidateLinkSerializer
    queryset = AtsCandidateLink.objects.none()

    def get_queryset(self):
        qs = AtsCandidateLink.objects.filter(job_link__connection__tenant=self.request.tenant).select_related(
            'job_link__connection', 'invite')
        for param, field in (('job_link', 'job_link_id'), ('interview', 'invite__interview_id')):
            if value := self.request.query_params.get(param):
                qs = qs.filter(**{field: serializers.UUIDField().run_validation(value)})
        return qs


class ResultPushView(RecruitingView):
    def post(self, request, pk):
        """Send the result to the ATS again."""
        link = AtsCandidateLink.objects.select_related('job_link__connection', 'invite__interview').filter(
            pk=pk, job_link__connection__tenant=request.tenant).first()
        if link is None:
            raise AtsRejected('Not found.', 'not_found', 404)
        interview = link.invite.interview
        if interview is None or result_push_services.compose_note(interview) is None:
            raise AtsRejected('There is no score or decision to send yet.', 'nothing_to_send', 409)
        result_push_services.retry_push(link)
        audit(request, 'ats.result_push_requested', link.invite, provider=link.job_link.connection.provider)
        link.refresh_from_db()
        return Response(CandidateLinkSerializer(link).data, status=202)


class VendorWebhookView(APIView):
    """Called by the ATS. The signature is the credential; an unknown id and a bad signature look the same."""
    authentication_classes: list = []
    permission_classes = [AllowAny]

    @extend_schema(exclude=True)
    def post(self, request, connection_id):
        body = request.body
        conn = AtsConnection.objects.filter(pk=connection_id, tenant__is_active=True).exclude(
            status=AtsConnection.Status.DISCONNECTED).first()
        payload = None
        if conn is not None:
            try:
                secret = connection_services.credentials_of(conn).get('webhook_secret', '')
            except AtsRejected:
                secret = ''
            payload = webhook_receiver.verified_payload(conn.provider, secret, request.headers, body)
        if payload is None:
            return Response({'error': 'invalid_signature', 'detail': 'The signature does not match.'}, status=401)
        return Response({'queued': webhook_receiver.handle(conn, payload)})
