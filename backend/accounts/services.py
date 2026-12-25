from __future__ import annotations

from api.client_ip import request_ip

from .auth import Principal
from .models import AuditLog


def actor(request) -> tuple[object | None, str]:
    """(user or None, label) of whoever made this request."""
    if isinstance(request.user, Principal):
        return None, 'api-key'
    return request.user, request.user.email or request.user.get_username()


def audit(request, action: str, obj=None, **details) -> None:
    user, label = actor(request)
    AuditLog.objects.create(tenant=request.tenant, user=user, actor=label, action=action,
                            object_type=obj._meta.model_name if obj is not None else '', object_id=str(obj.pk) if obj is not None else '',
                            details=details, ip=request_ip(request))
