"""
Tamper-evident audit log. Every persisted proctoring event carries
``hash = sha256(prev_hash || canonical_json(record))``. Editing, deleting or
reordering any row breaks the chain from that point on, which ``verify_chain``
reports. (Tamper-*evident*, not tamper-proof: a DB admin who rewrites the
whole tail can re-hash it, so anchor the head hash externally -- webhooks send
it -- if you need non-repudiation.)
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Iterable, Mapping

GENESIS = '0' * 64
_SURROGATES = re.compile('[\ud800-\udfff]')


def _text(value: str) -> str:
    """jsonb refuses NUL and half a surrogate pair; a whole pair is read back as the one character it stands for."""
    value = value.replace('\x00', '')
    if _SURROGATES.search(value):
        value = value.encode('utf-16', 'surrogatepass').decode('utf-16', 'replace')
    return value


def plain(value: Any, depth: int = 0) -> Any:
    """The value as PostgreSQL gives it back from a jsonb column. What is hashed must be what is stored: jsonb has no NUL characters, no lone
    surrogates, no NaN, no -0.0, and writes 1e+16 as 10000000000000000, which would look like tampering later."""
    if isinstance(value, str):
        return _text(value)
    if isinstance(value, bool) or value is None or isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        if value.is_integer() and abs(value) >= 1e15:
            return int(value)
        return (float(value) if abs(value) >= 1e-4 else round(float(value), 9)) + 0.0      # -0.0 + 0.0 is 0.0
    if depth > 6:
        return None
    if isinstance(value, Mapping):
        return {_text(str(k)): plain(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [plain(v, depth + 1) for v in value]
    return _text(str(value))


def canonical(record: Mapping) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(',', ':'), default=str).encode()


def link(prev_hash: str, record: Mapping) -> str:
    return hashlib.sha256(prev_hash.encode() + canonical(record)).hexdigest()


def verify_chain(records: Iterable[Mapping]) -> tuple[bool, int | None]:
    """records: ordered dicts with keys ``prev_hash``, ``hash`` and ``body``.
    Returns (ok, index_of_first_bad_record)."""
    prev = GENESIS
    for i, r in enumerate(records):
        if r['prev_hash'] != prev or link(prev, r['body']) != r['hash']:
            return False, i
        prev = r['hash']
    return True, None
