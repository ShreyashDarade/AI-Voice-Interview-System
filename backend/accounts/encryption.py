"""
Secrets that customers store (AI provider and ATS keys), encrypted at rest.

Every value gets AES-256-GCM with a key derived for its owner and purpose from the master key, and both are authenticated
with it. A value copied to another customer's row, or to another provider, cannot be opened. The master key lives only in the
environment (or a mounted file), never in the database, so a database dump alone reveals nothing.

Format: ``v2.<id of the master key>.<base64url(nonce + ciphertext)>``. To change the master key, put the new one in
``STORED_SECRETS_KEY`` and the old one in ``STORED_SECRETS_PREVIOUS``, run ``manage.py rotate_secrets``, then drop the old one.
"""
from __future__ import annotations

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings

NONCE = 12


class UnreadableSecret(RuntimeError):
    """The master key changed since this value was stored, or the value was moved or altered."""


_MESSAGE = 'A stored key cannot be read any more. Enter it again.'


def _id(master: str) -> str:
    return hashlib.sha256(b'key-id:' + master.encode()).hexdigest()[:8]


def _cipher(master: str, owner: str, purpose: str) -> AESGCM:
    return AESGCM(HKDF(algorithm=SHA256(), length=32, salt=owner.encode(), info=b'stored-secret:' + purpose.encode()).derive(master.encode()))


def _context(owner, purpose: str) -> tuple[str, bytes]:
    if not owner or not purpose:
        raise ValueError('a stored secret needs an owner and a purpose')
    return str(owner), f'{owner}|{purpose}'.encode()


def encrypt(value: str, owner, purpose: str) -> str:
    """``owner``: the tenant id; ``purpose``: what it is for, such as ``ai:google``."""
    who, bound = _context(owner, purpose)
    nonce = os.urandom(NONCE)
    body = _cipher(settings.STORED_SECRETS_KEY, who, purpose).encrypt(nonce, value.encode(), bound)
    return f'v2.{_id(settings.STORED_SECRETS_KEY)}.{base64.urlsafe_b64encode(nonce + body).decode()}'


def decrypt(token: str, owner, purpose: str) -> str:
    who, bound = _context(owner, purpose)
    masters = [settings.STORED_SECRETS_KEY, *settings.STORED_SECRETS_PREVIOUS]
    if token.startswith('v2.'):
        try:
            _, key_id, body = token.split('.')
            raw = base64.urlsafe_b64decode(body)
            master = next(m for m in masters if _id(m) == key_id)
            return _cipher(master, who, purpose).decrypt(raw[:NONCE], raw[NONCE:], bound).decode()
        except (ValueError, StopIteration, InvalidTag):
            raise UnreadableSecret(_MESSAGE) from None
    for m in masters:                       # stored before v2; ``rotate_secrets`` rewrites them
        try:
            return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b'stored-secrets:' + m.encode()).digest())).decrypt(token.encode()).decode()
        except InvalidToken:
            continue
    raise UnreadableSecret(_MESSAGE)


def is_current(token: str) -> bool:
    return token.startswith(f'v2.{_id(settings.STORED_SECRETS_KEY)}.')
