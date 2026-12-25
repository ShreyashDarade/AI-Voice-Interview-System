"""The four things we ask of any ATS, and the plain records they are answered with."""
from __future__ import annotations

import html
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

from .ats_errors import AtsRejected

#: A list longer than this is reported as an error, never cut short without saying so.
MAX_PAGES = 100
_EXTERNAL_ID = re.compile(r'^[A-Za-z0-9_-]{1,64}$')


@dataclass(frozen=True)
class AtsJob:
    id: str
    title: str
    description: str = ''
    department: str = ''
    location: str = ''


@dataclass(frozen=True)
class AtsStage:
    id: str
    name: str


@dataclass(frozen=True)
class AtsCandidate:
    application_id: str
    candidate_id: str
    name: str
    email: str


@dataclass(frozen=True)
class CredentialField:
    name: str
    label: str
    required: bool = True
    secret: bool = True
    help: str = ''


WEBHOOK_SECRET = CredentialField('webhook_secret', 'Webhook secret', required=False,
                                 help='Only needed to import candidates automatically when they change stage.')


class AtsAdapter(ABC):
    name: str
    fields: tuple[CredentialField, ...]

    def __init__(self, credentials: dict):
        self.credentials = credentials
        self._client = None

    def close(self) -> None:
        if self._client is not None:
            self._client.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    @abstractmethod
    def verify(self) -> None:
        """Raise unless the credentials work for listing jobs."""

    @abstractmethod
    def list_open_jobs(self) -> list[AtsJob]: ...

    @abstractmethod
    def get_job(self, job_id: str) -> AtsJob:
        """One job with its description."""

    @abstractmethod
    def list_stages(self, job_id: str) -> list[AtsStage]: ...

    @abstractmethod
    def list_candidates(self, job_id: str, stage_id: str) -> list[AtsCandidate]:
        """Active candidates of this job who are in this stage now."""

    @abstractmethod
    def write_result(self, *, candidate_id: str, application_id: str, text: str) -> None:
        """Attach a plain-text note to the candidate."""


def check_external_id(value: str) -> str:
    """Their ids go into URL paths, so only accept what their ids look like."""
    if not isinstance(value, str) or not _EXTERNAL_ID.match(value):
        raise AtsRejected('That is not a valid identifier.', 'invalid', 400)
    return value


def too_many(vendor: str) -> AtsRejected:
    return AtsRejected(f'{vendor} returned more than {MAX_PAGES} pages; this list is too long to import.', 'ats_list_too_long', 409)


MAX_HTML = 100_000


def html_to_text(value: str) -> str:
    """Job descriptions arrive as HTML, sometimes entity-escaped."""
    # The patterns stop at the next "<" and the length is limited: whoever writes the text must not be able to keep this process busy.
    text = (value or '')[:MAX_HTML]
    if '&lt;' in text:
        text = html.unescape(text)
    for tag in ('script', 'style'):
        text = _without(text, tag)
    text = re.sub(r'(?i)<li\b[^<>]*>', '\n- ', text)
    text = re.sub(r'(?i)<(?:br|/p|/div|/h[1-6]|/ul|/ol)\b[^<>]*>', '\n', text)
    text = html.unescape(re.sub(r'<[^<>]+>', '', text)).replace('\xa0', ' ')
    return '\n'.join(re.sub(r'\n{3,}', '\n\n', '\n'.join(line.rstrip() for line in text.splitlines())).strip().splitlines())


def _without(text: str, tag: str) -> str:
    """Cut every <tag>...</tag> in one pass; an unclosed one ends the text."""
    low, out, at = text.lower(), [], 0
    while (start := low.find(f'<{tag}', at)) >= 0:
        out.append(text[at:start])
        end = low.find(f'</{tag}', start)
        if end < 0 or (close := low.find('>', end)) < 0:
            return ''.join(out)
        at = close + 1
    return ''.join(out) + text[at:]
