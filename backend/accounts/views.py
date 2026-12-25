"""Organisation, members, API key and webhooks for signed-in recruiters."""
from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth import logout
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import serializers, status
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import APIException
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.serializers import NameField
from api.throttling import WriteScopedThrottle
from interview.interviewer_prompts import LANGUAGES
from core.db_release import hand_back_connection
from core.models import Interview
from llm.model_factory import PURPOSES, ModelFactory
from llm.providers import PROVIDERS, InvalidKey, ProviderUnreachable, check_key, describe
from proctoring import webhooks
from proctoring.framework.policy import ACCOMMODATIONS, PRESETS
from proctoring.models import ProctorSession, Tenant, WebhookDelivery

from .auth import ANY_KIND, membership
from .encryption import UnreadableSecret, decrypt, encrypt
from .recent_login import require_recent_login
from .models import AiChoice, AiKey, AuditLog, MemberInvite, Membership, Role
from .services import audit
from .usage_services import summary

OWNER_ONLY = (Role.OWNER,)
JOIN_DAYS = 7              # one day on a server without e-mail, where nothing proves that an address belongs to whoever uses the link


@method_decorator(ensure_csrf_cookie, name='get')
class MeView(APIView):
    """Who is signed in. Always 200, and sets the CSRF cookie the web app needs."""
    authentication_classes = [SessionAuthentication]
    permission_classes = [AllowAny]

    def get(self, request):
        user = request.user
        mine = {x.kind: x for x in Membership.objects.select_related('tenant').filter(user=user, tenant__is_active=True)} if user.is_authenticated else {}
        m = membership(request, ANY_KIND) if user.is_authenticated else None
        return Response({
            'user': {'email': user.email} if user.is_authenticated else None,
            'organisation': m and {'id': str(m.tenant_id), 'name': m.tenant.name, 'role': m.role, 'kind': m.tenant.kind},
            'spaces': {k: k in mine and {'name': mine[k].tenant.name, 'role': mine[k].role} or None for k in ANY_KIND},
            'features': {'email': settings.EMAIL_ENABLED, 'test_mail': settings.TEST_MAIL, 'face_match': settings.PROCTOR['ENABLE_IDENTITY']},
            # purposes that still lack a model; interviews need none missing
            'ai_missing': ModelFactory(m.tenant).missing if m else [],
            # with earlier interviews the app stays open without a key, so that nobody is locked out of their results
            'has_interviews': Interview.objects.filter(tenant=m.tenant).exists() if m else False,
            'languages': LANGUAGES, 'policies': sorted(PRESETS), 'accommodations': sorted(ACCOMMODATIONS)})


class OrganisationSerializer(serializers.ModelSerializer):
    name = NameField(max_length=120, min_length=2)
    default_policy = serializers.ChoiceField(choices=sorted(PRESETS), required=False)
    evidence_retention_days = serializers.IntegerField(min_value=1, max_value=730, allow_null=True, required=False)
    webhook_url = serializers.URLField(allow_blank=True, required=False)

    class Meta:
        model = Tenant
        fields = ['name', 'default_policy', 'evidence_retention_days', 'webhook_url', 'api_key_prefix']
        read_only_fields = ['api_key_prefix']

    def validate_webhook_url(self, url):
        if url:
            try:
                webhooks.resolve_public(url)
            except webhooks.UnsafeUrl as exc:
                raise serializers.ValidationError(str(exc))
        return url


class CreateOrganisationView(APIView):
    """Open a space: a hiring team, or one's own to practise in. A person can have one of each."""
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        name = NameField(max_length=120, min_length=2).run_validation(request.data.get('name'))
        kind = serializers.ChoiceField(choices=Tenant.Kind.choices).run_validation(request.data.get('kind', Tenant.Kind.COMPANY))
        try:
            with transaction.atomic():
                tenant, _ = Tenant.create_with_key(name, kind=kind, default_policy='practice' if kind == Tenant.Kind.PRACTICE else 'standard')
                Membership.objects.create(user=request.user, tenant=tenant, role=Role.OWNER)
        except IntegrityError:
            return Response({'error': 'already_member', 'detail': 'You already have a space of this kind.'}, status=409)
        return Response({'id': str(tenant.id), 'name': tenant.name, 'role': Role.OWNER, 'kind': tenant.kind}, status=status.HTTP_201_CREATED)


class OrganisationView(APIView):
    tenant_kinds = ANY_KIND
    write_roles = OWNER_ONLY

    def get(self, request):
        return Response(OrganisationSerializer(request.tenant).data)

    def patch(self, request):
        ser = OrganisationSerializer(request.tenant, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        if ser.validated_data.get('webhook_url', request.tenant.webhook_url) != request.tenant.webhook_url:
            require_recent_login(request)                     # results of every interview would go to the new address
        ser.save()
        audit(request, 'organisation.updated', request.tenant, fields=sorted(ser.validated_data))
        return Response(ser.data)

    def delete(self, request):
        """Delete the space with everything in it. It closes at once; a job erases the data. ``name`` must be repeated."""
        require_recent_login(request)
        t = request.tenant
        if request.data.get('name') != t.name:
            return Response({'error': 'name_differs', 'detail': 'Type the exact name to confirm.'}, status=400)
        if ProctorSession.objects.filter(tenant=t, state__in=[ProctorSession.State.ACTIVE, ProctorSession.State.PAUSED]).exists():
            return Response({'error': 'interview_active', 'detail': 'An interview is running. End it first.'}, status=409)
        from .tasks import erase_space
        with transaction.atomic():
            Tenant.objects.filter(pk=t.pk).update(is_active=False)
            Membership.objects.filter(tenant=t).delete()
            AiKey.objects.filter(tenant=t).delete()
            erase_space.defer(tenant_id=str(t.pk))
        return Response(status=204)


class ApiKeyView(APIView):
    write_roles = OWNER_ONLY

    def post(self, request):
        """Issue a new key. The previous one stops working."""
        require_recent_login(request)
        key = request.tenant.rotate_key()
        audit(request, 'api_key.rotated', request.tenant)
        return Response({'api_key': key})


class ProviderUnavailable(APIException):
    status_code = 503
    default_code = 'provider_unavailable'


def _check(provider: str, key: str) -> list[dict]:
    hand_back_connection()
    try:
        models = check_key(provider, key)
    except InvalidKey as exc:
        raise serializers.ValidationError({'api_key': str(exc)})
    except ProviderUnreachable as exc:
        raise ProviderUnavailable(str(exc))
    if not models:
        raise serializers.ValidationError({'api_key': 'The key is valid, but it cannot use any model. Check its quota and billing.'})
    return models


def _ai_state(tenant) -> dict:
    f = ModelFactory(tenant)
    return {'providers': describe(),
            'keys': [{'provider': k.provider, 'ends_with': k.ends_with, 'checked_at': k.checked_at, 'models': k.models,
                      'rejected_at': k.rejected_at, 'last_used_at': k.last_used_at}
                     for k in AiKey.objects.filter(tenant=tenant).order_by('id')],
            'usage': summary(tenant.id), 'daily_interview_minutes': f.daily_minutes,
            'choices': {p: f.chosen(p) for p in PURPOSES}, 'missing': f.missing}


class NoStore:
    """Nothing about keys belongs in a browser or proxy cache."""

    def finalize_response(self, *args, **kwargs):
        response = super().finalize_response(*args, **kwargs)
        response['Cache-Control'] = 'no-store'
        return response


class AiView(NoStore, APIView):
    """The organisation's AI keys, what they can use, and which model does what."""
    tenant_kinds = ANY_KIND
    read_roles = write_roles = OWNER_ONLY

    def get(self, request):
        return Response(_ai_state(request.tenant))

    def patch(self, request):
        """Choose models: ``{"voice": "google:gemini-live-1"}``, or ``{"provider": "openai"}`` to run all it can do on one provider.
        Only models a saved key can use are accepted."""
        f, picks = ModelFactory(request.tenant), {}
        wanted = dict(request.data)
        if 'daily_interview_minutes' in wanted:
            require_recent_login(request)
            picks['daily_interview_minutes'] = serializers.IntegerField(min_value=5, max_value=100_000, allow_null=True).run_validation(wanted.pop('daily_interview_minutes'))
        if provider := wanted.pop('provider', None):
            wanted = {p: m for p in PURPOSES if (m := f.suggested(p, str(provider)))} | wanted
            if not wanted:
                raise serializers.ValidationError({'provider': 'There is no key for this provider.'})
        for purpose, spec in wanted.items():
            if purpose not in PURPOSES or spec not in {m['id'] for m in f.available(PURPOSES[purpose])}:
                raise serializers.ValidationError({purpose: 'None of your keys can use this model for this.'})
            picks[f'{purpose}_model'] = spec
        AiChoice.objects.update_or_create(tenant=request.tenant, defaults=picks)
        audit(request, 'ai.models_chosen', request.tenant, **picks)
        return Response(_ai_state(request.tenant))


class AiKeysView(NoStore, APIView):
    """Add or replace a key. It is checked first, model by model; this takes up to half a minute."""
    tenant_kinds = ANY_KIND
    write_roles = OWNER_ONLY
    throttle_classes = [WriteScopedThrottle]
    throttle_scope = 'ai'

    def post(self, request):
        provider = serializers.ChoiceField(choices=list(PROVIDERS)).run_validation(request.data.get('provider'))
        key = serializers.RegexField(r'^[\x21-\x7e]{8,400}$', error_messages={'invalid': 'That does not look like an API key.'}).run_validation(request.data.get('api_key'))
        require_recent_login(request)
        models = _check(provider, key)
        AiKey.objects.update_or_create(tenant=request.tenant, provider=provider, defaults={
            'key_encrypted': encrypt(key, request.tenant.pk, f'ai:{provider}'), 'ends_with': key[-4:], 'models': models,
            'checked_at': timezone.now(), 'rejected_at': None})
        audit(request, 'ai.key_saved', request.tenant, provider=provider, models=len(models))
        return Response(_ai_state(request.tenant), status=201)


class AiKeyView(NoStore, APIView):
    tenant_kinds = ANY_KIND
    write_roles = OWNER_ONLY
    throttle_classes = [WriteScopedThrottle]
    throttle_scope = 'ai'

    def _row(self, request, provider):
        return get_object_or_404(AiKey, tenant=request.tenant, provider=provider)

    def post(self, request, provider):
        """Check the saved key again, for example after its quota changed."""
        row = self._row(request, provider)
        try:
            key = decrypt(row.key_encrypted, request.tenant.pk, f'ai:{provider}')
        except UnreadableSecret as exc:
            raise serializers.ValidationError({'api_key': str(exc)})
        row.models, row.checked_at, row.rejected_at = _check(provider, key), timezone.now(), None
        row.save(update_fields=['models', 'checked_at', 'rejected_at'])
        return Response(_ai_state(request.tenant))

    def delete(self, request, provider):
        require_recent_login(request)
        self._row(request, provider).delete()
        audit(request, 'ai.key_removed', request.tenant, provider=provider)
        return Response(_ai_state(request.tenant))


class WebhookView(NoStore, APIView):
    read_roles = write_roles = OWNER_ONLY
    throttle_classes = [WriteScopedThrottle]
    throttle_scope = 'ai'

    def get(self, request):
        rows = WebhookDelivery.objects.filter(tenant=request.tenant).order_by('-created_at')[:50]
        return Response({'deliveries': [
            {'id': str(d.id), 'event_type': d.event_type, 'status': d.status, 'attempts': d.attempts,
             'last_error': d.last_error, 'created_at': d.created_at} for d in rows]})

    def put(self, request):
        """Show the signing secret, or with ``{"new": true}`` replace it. Whoever knows it can write messages that look like ours."""
        require_recent_login(request)
        t = request.tenant
        if request.data.get('new') is True:
            t.webhook_secret = Tenant.new_webhook_secret()
            t.save(update_fields=['webhook_secret'])
            audit(request, 'webhook.secret_replaced', t)
        return Response({'secret': t.webhook_secret})

    def post(self, request):
        """Send a ping to the configured URL."""
        d = webhooks.queue(request.tenant, 'ping', {'message': 'Webhook configured'})
        if d is None:
            return Response({'error': 'no_webhook_url', 'detail': 'Save a webhook URL first.'}, status=409)
        return Response({'id': str(d.id)}, status=202)


class MembersView(APIView):
    write_roles = OWNER_ONLY

    def get(self, request):
        members = Membership.objects.filter(tenant=request.tenant).select_related('user').order_by('created_at')
        invites = MemberInvite.objects.filter(tenant=request.tenant, accepted_at=None, expires_at__gt=timezone.now())
        return Response({'members': [{'id': m.pk, 'email': m.user.email, 'role': m.role, 'you': m.user_id == request.user.pk} for m in members],
                         'invites': [{'id': str(i.id), 'email': i.email, 'role': i.role, 'expires_at': i.expires_at} for i in invites]})

    def post(self, request):
        """Create a single-use join link."""
        require_recent_login(request)
        email = serializers.EmailField().run_validation(request.data.get('email'))
        role = serializers.ChoiceField(choices=Role.choices).run_validation(request.data.get('role', Role.RECRUITER))
        if role == Role.OWNER and not settings.EMAIL_ENABLED:
            # without letters nobody can prove whose address it is, and the link alone opens the door
            return Response({'error': 'no_owner_links', 'detail': 'This server sends no e-mail, so a link cannot make somebody an owner. Invite them as a recruiter and change the role once they have joined.'}, status=409)
        token = secrets.token_urlsafe(24)
        MemberInvite.objects.filter(tenant=request.tenant, email__iexact=email, accepted_at=None).delete()      # one open link per person
        inv = MemberInvite.objects.create(
            tenant=request.tenant, email=email.lower(), role=role, invited_by=request.user,
            token_hash=hashlib.sha256(token.encode()).hexdigest(), expires_at=timezone.now() + timedelta(days=JOIN_DAYS if settings.EMAIL_ENABLED else 1))
        audit(request, 'member.invited', inv, email=email, role=role)
        return Response({'id': str(inv.id), 'url': f'{settings.APP_BASE_URL}/join/{token}', 'expires_at': inv.expires_at}, status=201)


class MemberView(APIView):
    write_roles = OWNER_ONLY

    def _member(self, request, pk):
        return Membership.objects.select_related('user').filter(pk=pk, tenant=request.tenant).first()

    def patch(self, request, pk):
        role = serializers.ChoiceField(choices=Role.choices).run_validation(request.data.get('role'))
        return self._change(request, pk, role)

    def delete(self, request, pk):
        return self._change(request, pk, None)

    def _change(self, request, pk, role):
        require_recent_login(request)
        with transaction.atomic():
            return self._apply(request, pk, role)

    def _apply(self, request, pk, role):
        Tenant.objects.select_for_update().get(pk=request.tenant.pk)       # serialises the last-owner check
        m = self._member(request, pk)
        if m is None:
            return Response({'error': 'not_found'}, status=404)
        last_owner = m.role == Role.OWNER and Membership.objects.filter(tenant=request.tenant, role=Role.OWNER).count() == 1
        if last_owner and role != Role.OWNER:
            return Response({'error': 'last_owner', 'detail': 'An organisation needs at least one owner.'}, status=409)
        if role != Role.OWNER:
            # links that this person could still use, or handed out as an owner, go with the access they stood for
            MemberInvite.objects.filter(tenant=request.tenant, accepted_at=None).filter(Q(email__iexact=m.user.email) | Q(invited_by=m.user_id)).delete()
        if role is None:
            audit(request, 'member.removed', m, email=m.user.email)
            m.delete()
        else:
            m.role = role
            m.save(update_fields=['role'])
            audit(request, 'member.role_changed', m, email=m.user.email, role=role)
        return Response(status=204)


class JoinView(APIView):
    """Accept a member invitation as the signed-in user."""
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request, token):
        inv = MemberInvite.objects.select_for_update().select_related('tenant').filter(
            token_hash=hashlib.sha256(token.encode()).hexdigest(), accepted_at=None, expires_at__gt=timezone.now()).first()
        if inv is None:
            return Response({'error': 'invite_not_found', 'detail': 'This link is not valid any more.'}, status=404)
        if settings.EMAIL_ENABLED and not EmailAddress.objects.filter(user=request.user, email__iexact=inv.email, verified=True).exists():
            return Response({'error': 'unconfirmed_address', 'detail': 'This invitation is for another address, or yours is not confirmed yet. Sign in with the address it was sent to and confirm it first.'}, status=403)
        if inv.email != request.user.email.lower():
            return Response({'error': 'wrong_account', 'detail': 'This invitation is for another address. Sign in with the one it was made for.'}, status=403)
        if Membership.objects.filter(user=request.user, kind=inv.tenant.kind).exists():
            return Response({'error': 'already_member', 'detail': 'You already have a hiring team. Leave or delete it under Settings, then open this link again.'}, status=409)
        Membership.objects.create(user=request.user, tenant=inv.tenant, role=inv.role)
        inv.accepted_at = timezone.now()
        inv.save(update_fields=['accepted_at'])
        return Response({'name': inv.tenant.name, 'role': inv.role})


class MemberInviteView(APIView):
    write_roles = OWNER_ONLY

    def delete(self, request, pk):
        """Withdraw a join link that was not used yet."""
        inv = get_object_or_404(MemberInvite, pk=pk, tenant=request.tenant, accepted_at=None)
        audit(request, 'member.invite_withdrawn', inv, email=inv.email)
        inv.delete()
        return Response(status=204)


class LeaveView(APIView):
    """Leave this space. Its last owner closes it instead (``DELETE /api/organisation/``)."""
    write_roles = (Role.OWNER, Role.RECRUITER, Role.REVIEWER)

    @transaction.atomic
    def post(self, request):
        require_recent_login(request)
        Tenant.objects.select_for_update().get(pk=request.tenant.pk)
        m = Membership.objects.get(tenant=request.tenant, user=request.user)
        if m.role == Role.OWNER and Membership.objects.filter(tenant=request.tenant, role=Role.OWNER).count() == 1:
            return Response({'error': 'last_owner', 'detail': 'You are the only owner. Make somebody else an owner first, or delete the space.'}, status=409)
        audit(request, 'member.left', m, email=request.user.email)
        MemberInvite.objects.filter(tenant=request.tenant, accepted_at=None).filter(Q(email__iexact=request.user.email) | Q(invited_by=request.user.pk)).delete()
        m.delete()
        return Response(status=204)


class AccountView(APIView):
    """Delete one's own sign-in. Spaces come first, so that nobody deletes a team's interviews by accident."""
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def delete(self, request):
        require_recent_login(request)
        if Membership.objects.filter(user=request.user).exists():
            return Response({'error': 'has_spaces', 'detail': 'Leave or delete your spaces first.'}, status=409)
        user = request.user
        logout(request._request)
        user.delete()
        return Response(status=204)


class AuditLogView(APIView):
    read_roles = OWNER_ONLY

    def get(self, request):
        """The newest 100; ``?before=<id>`` goes further back, so that nobody can push an entry out of sight."""
        rows = AuditLog.objects.filter(tenant=request.tenant)
        if before := request.query_params.get('before'):
            rows = rows.filter(pk__lt=serializers.IntegerField(min_value=1).run_validation(before))
        return Response([{'id': r.pk, 'at': r.created_at, 'actor': r.actor, 'action': r.action, 'object_type': r.object_type,
                          'object_id': r.object_id, 'details': r.details} for r in rows[:100]])
