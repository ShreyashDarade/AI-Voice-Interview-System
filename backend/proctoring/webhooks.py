"""Signed webhooks (standardwebhooks.com format) with SSRF protection."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import socket
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from django.conf import settings
from django.db import transaction
from django.db.models import F
from standardwebhooks.webhooks import Webhook

from core.db_release import hand_back_connection

from .models import ProctorSession, Tenant, WebhookDelivery

logger = logging.getLogger(__name__)
# a name server that does not answer keeps its thread long after the caller gave up, so there are many threads, and one domain
# may only have a few of them: otherwise a handful of slow names stops every other team's lookups
_names = ThreadPoolExecutor(max_workers=32, thread_name_prefix='dns')
_PER_DOMAIN = 4
_asking: Counter = Counter()
_asking_lock = threading.Lock()
# NAT64 and the old IPv4-compatible form lead to an IPv4 address that the flags below do not look at
_VIA_IPV4 = tuple(ipaddress.ip_network(n) for n in ('64:ff9b::/96', '64:ff9b:1::/48', '::/96'))
_NOT_PUBLIC = 'webhook host does not resolve to a public address'   # one message: it must not tell which internal names exist


class UnsafeUrl(ValueError):
    pass


class DeliveryFailed(Exception):
    """Raised so the job queue retries with backoff."""


def _public(a) -> bool:
    if a.version == 6:
        if a.ipv4_mapped or a.is_site_local or any(a in n for n in _VIA_IPV4):
            return False
        if a.sixtofour and not _public(a.sixtofour):
            return False
    return a.is_global and not a.is_multicast


def _domain(host: str) -> str:
    """The part of a name that somebody had to register: every name below it is answered by the same owner."""
    labels = host.lower().rstrip('.').split('.')
    two_part = len(labels) > 2 and len(labels[-1]) == 2 and labels[-2] in ('co', 'com', 'net', 'org', 'ac', 'gov', 'edu')
    return '.'.join(labels[-3 if two_part else -2:])


def _lookup(host: str, port: int) -> list:
    domain = _domain(host)
    with _asking_lock:
        if _asking[domain] >= _PER_DOMAIN:
            raise TimeoutError
        _asking[domain] += 1

    def done(_) -> None:
        with _asking_lock:
            _asking[domain] -= 1
            if not _asking[domain]:
                del _asking[domain]

    answer = _names.submit(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)
    answer.add_done_callback(done)
    try:
        return answer.result(timeout=5)
    except TimeoutError:
        answer.cancel()                    # if it has not started, it never will
        raise


def resolve_public(url: str) -> tuple[str, str, int]:
    """Return (public ip, hostname, port). The caller connects to that exact address, so DNS cannot change in between."""
    p = urlsplit(url)
    if p.scheme != 'https':
        raise UnsafeUrl('webhook must use https')
    if not p.hostname or p.username or p.password:
        raise UnsafeUrl('invalid webhook host')
    try:
        port = p.port or 443
        hand_back_connection()                    # whoever owns the name decides how long the answer takes
        infos = _lookup(p.hostname, port)
    except (socket.gaierror, ValueError, UnicodeError, TimeoutError):
        raise UnsafeUrl(_NOT_PUBLIC)
    addresses = [ipaddress.ip_address(i[4][0]) for i in infos]
    if not addresses or not all(_public(a) for a in addresses):
        raise UnsafeUrl(_NOT_PUBLIC)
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


async def _send(target: str, body: str, headers: dict, host: str) -> int:
    """The status only. ``timeout`` limits single reads, which a receiver can satisfy with one byte at a time for hours, so the whole
    attempt has a limit of its own, and the answer's text is never read."""
    limit = settings.PROCTOR['WEBHOOK_TIMEOUT_S']
    async with asyncio.timeout(limit * 1.5), httpx.AsyncClient(timeout=limit, follow_redirects=False, trust_env=False) as client:
        # connect to the address that was checked, but verify the certificate against the real host name
        async with client.stream('POST', target, content=body, headers=headers, extensions={'sni_hostname': host}) as r:
            return r.status_code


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
        status_code = asyncio.run(_send(target, body, headers, host))
        logger.info('webhook attempt', extra={'status': status_code, 'ms': round((time.perf_counter() - started) * 1000)})
        if not 200 <= status_code < 300:
            error = f'HTTP {status_code}'
    except TimeoutError:
        error = 'no answer in time'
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
