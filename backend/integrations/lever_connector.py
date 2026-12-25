"""Lever Data API v1. https://hire.lever.co/developer/documentation

API key as the Basic-auth user name, ``limit``/``offset`` pagination, 10 requests a second per key. A Lever
"posting" is a job and an "opportunity" is one person's candidacy, which is what notes are attached to.
"""
from __future__ import annotations

from . import vendor_http
from .ats_adapter import (MAX_PAGES, WEBHOOK_SECRET, AtsAdapter, AtsCandidate, AtsJob, AtsStage, CredentialField,
                          check_external_id, html_to_text, too_many)
from .ats_errors import AtsAuthFailed, AtsPermissionDenied

API_URL = 'https://api.lever.co/v1'


class LeverAdapter(AtsAdapter):
    name = 'Lever'
    fields = (CredentialField('api_key', 'API key', help='Settings > Integrations and API.'), WEBHOOK_SECRET)

    def __init__(self, credentials: dict):
        super().__init__(credentials)
        self._client = vendor_http.new_client(base_url=API_URL, auth=(credentials['api_key'], ''))

    def _call(self, method: str, path: str, **kwargs) -> dict:
        try:
            return vendor_http.send(self._client, self.name, method, path, **kwargs).json()
        except AtsPermissionDenied as exc:
            # seen live: a wrong key is answered 403 "Authentication incorrect", not the documented 401
            if 'Authentication incorrect' in str(exc):
                raise AtsAuthFailed(str(exc)) from exc
            raise

    def _list(self, path: str, params: list[tuple[str, str]]):
        offset = None
        for _ in range(MAX_PAGES):
            page = self._call('GET', path, params=params + [('limit', '100')] + ([('offset', offset)] if offset else []))
            yield from page.get('data') or []
            if not page.get('hasNext'):
                return
            offset = page['next']
        raise too_many(self.name)

    def verify(self) -> None:
        self._call('GET', '/postings', params={'limit': 1})

    @staticmethod
    def _job(p: dict) -> AtsJob:
        content, categories = p.get('content') or {}, p.get('categories') or {}
        parts = [content.get('description') or '']
        parts += [f"{x.get('text', '')}\n{html_to_text(x.get('content', ''))}" for x in content.get('lists') or []]
        parts.append(content.get('closing') or '')
        return AtsJob(p['id'], p.get('text') or '', '\n\n'.join(filter(None, parts)).strip(),
                      categories.get('department') or categories.get('team') or '', categories.get('location') or '')

    def list_open_jobs(self) -> list[AtsJob]:
        # without both distribution channels, internal-only published postings are left out
        params = [('state', 'published'), ('distributionChannel', 'public'), ('distributionChannel', 'internal')]
        return [self._job(p) for p in self._list('/postings', params)]

    def get_job(self, job_id: str) -> AtsJob:
        return self._job(self._call('GET', f'/postings/{check_external_id(job_id)}')['data'])

    def list_stages(self, job_id: str) -> list[AtsStage]:
        # Lever's pipeline stages are account-wide, not per posting
        return [AtsStage(s['id'], s['text']) for s in self._call('GET', '/stages')['data']]

    def list_candidates(self, job_id: str, stage_id: str) -> list[AtsCandidate]:
        params = [('posting_id', check_external_id(job_id)), ('stage_id', check_external_id(stage_id)), ('archived', 'false')]
        return [AtsCandidate(o['id'], o.get('contact') or o['id'], o.get('name') or '', (o.get('emails') or [''])[0])
                for o in self._list('/opportunities', params)]

    def write_result(self, *, candidate_id: str, application_id: str, text: str) -> None:
        self._call('POST', f'/opportunities/{check_external_id(application_id)}/notes', write=True, json={'value': text})
