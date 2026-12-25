"""Who is calling, and for which organisation.

* Integrators (server to server): ``Authorization: Bearer px_<prefix>_<secret>``
* Recruiters (browser): session cookie issued by django-allauth, plus CSRF
* Candidates (browser): ``Authorization: Bearer v1.<...>``, a short-lived token for exactly one session
"""
from __future__ import annotations

import hmac

from django.conf import settings
from django.http import Http404
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework import authentication, exceptions, permissions

from proctoring.framework import session_tokens
from proctoring.models import ProctorSession, Tenant

from .models import Membership, Role

ANY_KIND = (Tenant.Kind.COMPANY, Tenant.Kind.PRACTICE)
#: Role of a request made with an API key.
API = 'api'


class Principal:
    """Minimal ``request.user`` for callers that are not Django users (throttling keys off ``pk``)."""
    is_authenticated = True
    is_anonymous = False
    is_staff = False

    def __init__(self, pk: str):
        self.pk = pk


def membership(request, kinds) -> Membership | None:
    """The space this request is about: named by the page (``X-Space``, or ``?space=`` where a header is impossible), else the first that fits."""
    mine = {m.kind: m for m in Membership.objects.select_related('tenant').filter(user_id=request.user.pk, tenant__is_active=True)}
    wanted = request.headers.get('X-Space') or request.GET.get('space') or ''
    if wanted:
        return mine.get(wanted) if wanted in kinds else None
    return next((mine[k] for k in kinds if k in mine), None)


def _bearer(request) -> str:
    header = authentication.get_authorization_header(request).decode('latin-1')
    return header[7:].strip() if header.startswith('Bearer ') else ''


class ApiKeyAuthentication(authentication.BaseAuthentication):
    def authenticate(self, request):
        key = _bearer(request)
        if not key.startswith('px_'):
            return None
        parts = key.split('_', 2)
        tenant = Tenant.objects.filter(api_key_prefix=parts[1], is_active=True).first() if len(parts) == 3 else None
        if tenant is None or not hmac.compare_digest(tenant.api_key_hash, Tenant.hash_key(key)):
            raise exceptions.AuthenticationFailed('Invalid API key')
        return Principal(f'tenant:{tenant.id}'), tenant

    def authenticate_header(self, request):
        return 'Bearer'


class CandidateTokenAuthentication(authentication.BaseAuthentication):
    def authenticate(self, request):
        token = _bearer(request)
        if not token.startswith('v1.'):
            return None
        try:
            claims = session_tokens.verify(settings.PROCTOR['TOKEN_SECRET'], token, 'candidate')
        except session_tokens.TokenError as exc:
            raise exceptions.AuthenticationFailed(str(exc))
        return Principal(f"session:{claims['sub']}"), claims

    def authenticate_header(self, request):
        return 'Bearer'


class HasTenant(permissions.BasePermission):
    """Sets ``request.tenant`` and ``request.role``. Views narrow writes with ``write_roles`` and reads with ``read_roles``."""
    message = 'Sign in to an organisation or use an API key.'
    default_write = (Role.OWNER, Role.RECRUITER, API)
    default_read = (Role.OWNER, Role.RECRUITER, Role.REVIEWER, API)
    #: a student's workspace reaches only the views that say so with ``tenant_kinds``
    default_kinds = (Tenant.Kind.COMPANY,)

    def has_permission(self, request, view):
        if isinstance(request.auth, Tenant):
            tenant, role = request.auth, API
        else:
            user = request.user
            if not user or not user.is_authenticated or isinstance(user, Principal):
                return False
            m = membership(request, getattr(view, 'tenant_kinds', self.default_kinds))
            if m is None:
                self.message = 'Open a space for this first.'
                return False
            tenant, role = m.tenant, m.role
        request.tenant, request.role = tenant, role
        if tenant.kind not in getattr(view, 'tenant_kinds', self.default_kinds):
            self.message = 'This is not part of your kind of account.'
            return False
        allowed = (getattr(view, 'read_roles', self.default_read) if request.method in permissions.SAFE_METHODS
                   else getattr(view, 'write_roles', self.default_write))
        if role not in allowed:
            self.message = 'Your role does not allow this.'
            return False
        return True


class IsCandidate(permissions.BasePermission):
    """Candidate token scoped to the session in the URL."""

    def has_permission(self, request, view):
        return isinstance(request.auth, dict) and str(request.auth.get('sub')) == str(view.kwargs.get('session_id'))


def owned_session(request, session_id) -> ProctorSession:
    """The caller's session, or 404 (another organisation's session is indistinguishable from a missing one)."""
    s = ProctorSession.objects.select_related('tenant', 'interview').filter(
        pk=session_id, tenant_id=request.tenant.id).first()
    if s is None:
        raise Http404
    return s


class _ApiKeyScheme(OpenApiAuthenticationExtension):
    target_class = ApiKeyAuthentication
    name = 'apiKey'

    def get_security_definition(self, auto_schema):
        return {'type': 'http', 'scheme': 'bearer', 'description': 'Organisation API key (px_...)'}


class _CandidateScheme(OpenApiAuthenticationExtension):
    target_class = CandidateTokenAuthentication
    name = 'candidateToken'

    def get_security_definition(self, auto_schema):
        return {'type': 'http', 'scheme': 'bearer', 'description': 'Candidate session token (v1...)'}
