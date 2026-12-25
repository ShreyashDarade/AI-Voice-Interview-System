"""Signed webhooks (standardwebhooks.com format) with SSRF protection."""
from __future__ import annotations

import ipaddress
import json
import logging
import socket
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from django.conf import settings
from django.db import transaction
from django.db.models import F
from standardwebhooks.webhooks import Webhook

from .models import ProctorSession, Tenant, WebhookDelivery

logger = logging.getLogger(__name__)


class UnsafeUrl(ValueError):
    pass


class DeliveryFailed(Exception):
    """Raised so the job queue retries with backoff."""


def resolve_public(url: str) -> tuple[str, str, int]:
    """Return (public ip, hostname, port). The caller connects to that exact address, so DNS cannot change in between."""
    p = urlsplit(url)
    if p.scheme != 'https':
        raise UnsafeUrl('webhook must use https')
    if not p.hostname or p.username or p.password:
        raise UnsafeUrl('invalid webhook host')
    try:
        port = p.port or 443
        infos = socket.getaddrinfo(p.hostname, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, ValueError):
        raise UnsafeUrl('webhook host does not resolve')
    addresses = [ipaddress.ip_address(i[4][0]) for i in infos]
    if not addresses or any(not a.is_global or a.is_multicast for a in addresses):
        raise UnsafeUrl('webhook host resolves to a non-public address')
    return str(addresses[0]), p.hostname, port


def queue(tenant: Tenant, event_type: str, data: dict, session: ProctorSession | None = None) -> WebhookDelivery | None:
    """Record a delivery and its job in the caller's transaction."""
    if not tenant.webhook_url or not tenant.is_active:
        return None
    from .tasks import deliver_webhook
    d = WebhookDelivery.objects.create(tenant=tenant, session=session, event_type=event_type, payload={
        'type': event_type, 'timestamp': datetime.now(timezone.utc).isoformat(), 'data': data})
    deliver_webhook.defer(delivery_id=str(d.id))
    return d


def enqueue(session: ProctorSession, event_type: str, extra: dict | None = None) -> WebhookDelivery | None:
    return queue(session.tenant, event_type, {
        'session_id': str(session.id), 'interview_id': str(session.interview_id), 'external_ref': session.external_ref,
        'state': session.state, 'verdict': session.verdict, 'risk_score': round(session.risk_score, 1),
        'strikes': session.strikes, 'audit_chain_head': session.chain_head, **(extra or {})}, session)


def deliver(delivery_id: str, *, last_attempt: bool) -> None:
    """One delivery attempt. No transaction or row lock is held while the remote server answers."""
    d = WebhookDelivery.objects.select_related('tenant').filter(pk=delivery_id).first()
    if d is None or d.status == WebhookDelivery.Status.SENT:
        return
    t, error = d.tenant, ''
    try:
        ip, host, port = resolve_public(t.webhook_url)
        parts = urlsplit(t.webhook_url)
        body = json.dumps(d.payload, separators=(',', ':'))
        now = datetime.now(timezone.utc)
        target = f"https://{f'[{ip}]' if ':' in ip else ip}:{port}{parts.path or '/'}" + (f'?{parts.query}' if parts.query else '')
        started = time.perf_counter()
        headers = {'Host': host if port == 443 else f'{host}:{port}', 'Content-Type': 'application/json', 'webhook-id': str(d.id),
                   'webhook-timestamp': str(int(now.timestamp())),
                   'webhook-signature': Webhook(t.webhook_secret).sign(str(d.id), now, body)}
        with httpx.Client(timeout=settings.PROCTOR['WEBHOOK_TIMEOUT_S'], follow_redirects=False, trust_env=False) as client:
            # connect to the address that was checked, but verify the certificate against the real host name
            r = client.post(target, content=body, headers=headers, extensions={'sni_hostname': host})
        logger.info('webhook attempt', extra={'status': r.status_code, 'ms': round((time.perf_counter() - started) * 1000)})
        if not 200 <= r.status_code < 300:
            error = f'HTTP {r.status_code}'
    except UnsafeUrl as exc:
        error = str(exc)
    except httpx.HTTPError as exc:
        error = type(exc).__name__
    except Exception as exc:       # noqa: BLE001 - a bug here must show up as a failed delivery, not one that waits forever
        logger.exception('webhook delivery crashed')
        error = f'internal error ({type(exc).__name__})'
    status = WebhookDelivery.Status.SENT if not error else (
        WebhookDelivery.Status.FAILED if last_attempt else WebhookDelivery.Status.PENDING)
    with transaction.atomic():
        WebhookDelivery.objects.filter(pk=d.pk).update(status=status, attempts=F('attempts') + 1, last_error=error[:255])
    if error and not last_attempt:
        raise DeliveryFailed(error)
