"""Connecting and disconnecting an organisation's ATS, and using a stored connection."""
from __future__ import annotations

import json
from contextlib import contextmanager

from django.utils import timezone

from accounts import encryption
from core.db_release import hand_back_connection

from .ashby_connector import AshbyAdapter
from .ats_adapter import AtsAdapter
from .ats_errors import AtsAuthFailed, AtsError, AtsPermissionDenied, AtsRejected
from .greenhouse_connector import GreenhouseAdapter
from .lever_connector import LeverAdapter
from .models import AtsConnection, AtsJobLink, Provider

ADAPTERS: dict[str, type[AtsAdapter]] = {
    Provider.GREENHOUSE: GreenhouseAdapter, Provider.LEVER: LeverAdapter, Provider.ASHBY: AshbyAdapter}


def adapter_class(provider: str) -> type[AtsAdapter]:
    if provider not in ADAPTERS:
        raise AtsRejected('Unknown ATS.', 'not_found', 404)
    return ADAPTERS[provider]


def connect(tenant, provider: str, credentials: dict) -> AtsConnection:
    """Check the credentials with the vendor first; nothing is stored if they do not work."""
    cls = adapter_class(provider)
    values = {f.name: str(credentials.get(f.name) or '').strip() for f in cls.fields}
    missing = [f.label for f in cls.fields if f.required and not values[f.name]]
    if missing:
        raise AtsRejected(f'Enter: {", ".join(missing)}.', 'invalid', 400)
    if any(len(v) > 500 or not v.isascii() or not v.isprintable() for v in values.values()):
        raise AtsRejected('Keys are plain text of at most 500 characters.', 'invalid', 400)
    if values.get('user_id') and not values['user_id'].isdigit():
        raise AtsRejected('The acting user ID is a number.', 'invalid', 400)
    values = {k: v for k, v in values.items() if v}
    with cls(values) as adapter:
        adapter.verify()
    conn, _ = AtsConnection.objects.update_or_create(tenant=tenant, provider=provider, defaults={
        'credentials': encryption.encrypt(json.dumps(values), tenant.pk, f'ats:{provider}'), 'status': AtsConnection.Status.CONNECTED, 'last_error': ''})
    return conn


def disconnect(conn: AtsConnection) -> None:
    """Forget the credentials and stop automatic imports. Jobs, invites and their links stay."""
    conn.credentials, conn.status, conn.last_error = '', AtsConnection.Status.DISCONNECTED, ''
    conn.save(update_fields=['credentials', 'status', 'last_error', 'updated_at'])
    AtsJobLink.objects.filter(connection=conn).update(auto_import=False)


def get_connection(tenant, provider: str) -> AtsConnection:
    adapter_class(provider)
    conn = AtsConnection.objects.filter(tenant=tenant, provider=provider).exclude(
        status=AtsConnection.Status.DISCONNECTED).first()
    if conn is None:
        raise AtsRejected(f'Connect {Provider(provider).label} first.', 'ats_not_connected', 409)
    return conn


def credentials_of(conn: AtsConnection) -> dict:
    if conn.status == AtsConnection.Status.DISCONNECTED or not conn.credentials:
        raise AtsRejected(f'Connect {conn.get_provider_display()} first.', 'ats_not_connected', 409)
    try:
        return json.loads(encryption.decrypt(conn.credentials, conn.tenant_id, f'ats:{conn.provider}'))
    except encryption.UnreadableSecret as exc:
        raise AtsRejected(str(exc), 'ats_credentials_unreadable', 409) from exc


@contextmanager
def using(conn: AtsConnection):
    """The adapter for a stored connection. The outcome is recorded on the connection."""
    try:
        with adapter_class(conn.provider)(credentials_of(conn)) as adapter:
            hand_back_connection()                       # the vendor may take many seconds to answer
            yield adapter
    except AtsError as exc:
        fields = {'last_error': str(exc)[:300]}
        # Ashby answers 403 both for a deactivated key and for a missing permission; either way an owner has to act
        if isinstance(exc, (AtsAuthFailed, AtsPermissionDenied)):
            fields['status'] = AtsConnection.Status.ERROR
        _record(conn, fields)
        raise
    else:
        _record(conn, {'last_error': '', 'status': AtsConnection.Status.CONNECTED, 'last_sync_at': timezone.now()})


def _record(conn: AtsConnection, fields: dict) -> None:
    # a disconnect that happened during the call wins
    AtsConnection.objects.filter(pk=conn.pk).exclude(status=AtsConnection.Status.DISCONNECTED).update(**fields)
