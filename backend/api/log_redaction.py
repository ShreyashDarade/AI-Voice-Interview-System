"""Keeps credentials out of logs and crash reports: provider keys, our own tokens, and the secret part of candidate and join links."""
from __future__ import annotations

import re

_KEYS = re.compile(
    r'AIza[\w-]{20,}|AQ\.[\w-]{20,}|sk-[\w-]{16,}|gsk_\w{16,}|xai-[\w-]{16,}|px_[0-9a-f]{8}_[\w-]{20,}|whsec_[\w+/=-]{16,}'
    r'|v1\.[\w-]{16,}\.[\w-]{16,}|v2\.[0-9a-f]{8}\.[\w=-]{24,}|gAAAA[\w=-]{40,}')
_NAMED = re.compile(r'(?i)((?:api[_-]?key|authorization|x-goog-api-key|password|secret|client_secret|sessionid|csrftoken)["\']?\s*[:=]\s*["\']?(?:bearer\s+|basic\s+)?)([^\s"\',;&}]{6,})')
_LINKS = re.compile(r'(/(?:api/candidate|api/join|i|join|side|reset-password|verify-email)/)([\w-]{16,}(?:#[\w.\-]+)?)')


def scrub(text: str) -> str:
    return _LINKS.sub(r'\1<link>', _NAMED.sub(r'\1<hidden>', _KEYS.sub('<key>', text)))


def scrub_all(value, depth: int = 0):
    """The same for nested data, such as a Sentry event."""
    if isinstance(value, str):
        return scrub(value)
    if depth > 12:
        return '<cut>'
    if isinstance(value, dict):
        return {k: '<hidden>' if isinstance(v, str) and re.search(r'(?i)api_?key|password|secret|token|authorization|cookie', str(k)) else scrub_all(v, depth + 1)
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(scrub_all(v, depth + 1) for v in value)
    return value


class Scrubbed:
    """Wraps the last structlog processor, so tracebacks are covered as well."""

    def __init__(self, render):
        self.render = render

    def __call__(self, logger, name, event):
        out = self.render(logger, name, event)
        return scrub(out) if isinstance(out, str) else out


def sentry_event(event, hint):
    return scrub_all(event)
