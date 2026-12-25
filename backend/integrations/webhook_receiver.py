"""Verifying what a vendor posts to us, and reacting to a stage change.

Greenhouse: ``Signature: sha256 <hex>``, HMAC-SHA256 of the raw body (developers.greenhouse.io/webhooks.html).
Ashby:      ``Ashby-Signature: sha256=<hex>``, the same digest (developers.ashbyhq.com/docs/authenticating-webhooks).
Lever:      ``signature`` in the body, HMAC-SHA256 of ``token + triggeredAt`` (hire.lever.co/developer/documentation).

The payload is never trusted for data: a verified stage change only queues a re-read of the chosen stage through the
API, which is idempotent, so a repeated delivery invites nobody twice.
"""
from __future__ import annotations

import hashlib
import hmac
import json

from . import import_services
from .models import AtsJobLink, Provider

STAGE_CHANGE = {Provider.GREENHOUSE: ('action', 'candidate_stage_change'),
                Provider.LEVER: ('event', 'candidateStageChange'),
                Provider.ASHBY: ('action', 'candidateStageChange')}


def _digest(secret: str, message: bytes) -> str:
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def verified_payload(provider: str, secret: str, headers, body: bytes) -> dict | None:
    """The parsed body if the signature is right, else None."""
    if not secret:
        return None
    if provider == Provider.GREENHOUSE:
        if not _same(headers.get('Signature', ''), f'sha256 {_digest(secret, body)}'):
            return None
    elif provider == Provider.ASHBY:
        if not _same(headers.get('Ashby-Signature', ''), f'sha256={_digest(secret, body)}'):
            return None
    try:
        payload = json.loads(body)
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    if provider == Provider.LEVER:
        token, at, signature = payload.get('token'), payload.get('triggeredAt'), payload.get('signature')
        if not (isinstance(token, str) and isinstance(at, int) and isinstance(signature, str)):
            return None
        if not _same(signature, _digest(secret, f'{token}{at}'.encode())):
            return None
    return payload


def handle(conn, payload: dict) -> int:
    """Queue imports for a stage change; returns how many job links that concerns."""
    key, value = STAGE_CHANGE[conn.provider]
    if payload.get(key) != value:
        return 0
    ids = list(AtsJobLink.objects.filter(connection=conn, auto_import=True).exclude(stage_id='').values_list('pk', flat=True))
    for link_id in ids:
        import_services.queue_import(link_id)
    return len(ids)
