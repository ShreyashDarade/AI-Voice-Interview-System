"""Secrets that organisations store (provider and ATS keys), encrypted at rest."""
from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


class UnreadableSecret(RuntimeError):
    """The encryption secret changed since this value was stored."""


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b'stored-secrets:' + settings.STORED_SECRETS_KEY.encode()).digest()))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode() if value else ''


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode() if token else ''
    except InvalidToken:
        raise UnreadableSecret('A stored key cannot be read because the encryption secret changed. Enter it again.')
