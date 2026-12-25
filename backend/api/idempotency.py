"""
``Idempotency-Key``: a program that did not get an answer can send the same request again. The second one gets the first answer and nothing is
created twice. Keys are kept for a day.
"""
from __future__ import annotations

import hashlib
import json
from functools import wraps

from django.db import transaction
from rest_framework.exceptions import ValidationError
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from accounts.encryption import decrypt, encrypt
from accounts.models import IdempotentRequest

HEADER, PURPOSE = 'Idempotency-Key', 'idempotent-answer'


def idempotent(view):
    @wraps(view)
    def answer(self, request, *args, **kwargs):
        key = request.headers.get(HEADER, '').strip()
        if not key:
            return view(self, request, *args, **kwargs)
        if len(key) > 128:
            raise ValidationError({HEADER: 'At most 128 characters.'})
        fingerprint = hashlib.sha256(json.dumps([request.method, request.path, request.data], sort_keys=True, default=str).encode()).hexdigest()
        with transaction.atomic():
            # a second request waits here until the first has ended; when that one failed, its row is gone with it
            row, new = IdempotentRequest.objects.get_or_create(tenant=request.tenant, key=key, defaults={'fingerprint': fingerprint})
            if not new:
                if row.fingerprint != fingerprint:
                    return Response({'error': 'key_reused', 'detail': f'This {HEADER} was used for a different request.'}, status=422)
                return Response(json.loads(decrypt(row.body, request.tenant.pk, PURPOSE)), status=row.status, headers={'Idempotent-Replayed': 'true'})
            response = view(self, request, *args, **kwargs)
            if response.status_code >= 400:
                transaction.set_rollback(True)
                return response
            row.status, row.body = response.status_code, encrypt(JSONRenderer().render(response.data).decode(), request.tenant.pk, PURPOSE)
            row.save(update_fields=['status', 'body'])
            return response
    return answer


def forget(tenant_id, *ids) -> None:
    """Answers about something that was erased: sending the request again must not bring back a name or a link."""
    for row in IdempotentRequest.objects.filter(tenant=tenant_id).iterator():
        if row.body and any(str(i) in decrypt(row.body, tenant_id, PURPOSE) for i in ids):
            row.delete()
