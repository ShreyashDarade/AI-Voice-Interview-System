"""Client address, honouring only the proxies we run ourselves."""
from __future__ import annotations

import ipaddress

from django.conf import settings


def _pick(peer: str | None, forwarded: str) -> str | None:
    """With N trusted proxies the client is the Nth address from the right; anything further left is client-supplied."""
    n = settings.NUM_PROXIES
    ip = peer
    if n > 0 and forwarded:
        hops = [h.strip() for h in forwarded.split(',') if h.strip()]
        if hops:
            ip = hops[-min(n, len(hops))]
    try:
        return str(ipaddress.ip_address((ip or '').strip()))
    except ValueError:
        return None


def request_ip(request) -> str | None:
    return _pick(request.META.get('REMOTE_ADDR'), request.META.get('HTTP_X_FORWARDED_FOR', ''))


def scope_ip(scope) -> str | None:
    forwarded = ','.join(v.decode('latin-1') for k, v in scope.get('headers', []) if k == b'x-forwarded-for')
    client = scope.get('client')
    return _pick(client[0] if client else None, forwarded)
