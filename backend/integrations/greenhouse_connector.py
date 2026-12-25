"""Greenhouse Harvest v3 (v1/v2 are deprecated). https://harvestdocs.greenhouse.io

The customer creates a "Harvest V3 (OAuth)" credential and we use the client-credentials grant. List endpoints need
the acting user to be a Site Admin. Rate limits are fixed 30-second windows.
"""
from __future__ import annotations

import time
from urllib.parse import urlsplit

from . import vendor_http
from .ats_adapter import (MAX_PAGES, WEBHOOK_SECRET, AtsAdapter, AtsCandidate, AtsJob, AtsStage, CredentialField,
                          check_external_id, html_to_text, too_many)
from .ats_errors import AtsAuthFailed, AtsRateLimited, AtsRejected

TOKEN_URL = 'https://auth.greenhouse.io/token'
API_HOST = 'harvest.greenhouse.io'
API_URL = f'https://{API_HOST}/v3'
#: ``ids``-style filters accept at most this many values.
MAX_IDS = 50


class GreenhouseAdapter(AtsAdapter):
    name = 'Greenhouse'
    fields = (CredentialField('client_id', 'Client ID', secret=False, help='Harvest V3 (OAuth) credential.'),
              CredentialField('client_secret', 'Client secret'),
              CredentialField('user_id', 'Acting user ID', required=False, secret=False,
                              help='Numeric id of a Site Admin. Blank uses the credential\'s own service user.'),
              WEBHOOK_SECRET)

    def __init__(self, credentials: dict):
        super().__init__(credentials)
        self._client = vendor_http.new_client()
        self._token, self._token_expires = '', 0.0
        self._pause_until = 0.0

    # --- transport -------------------------------------------------------------
    def _access_token(self) -> str:
        if not self._token or time.time() > self._token_expires - 60:
            data = {'grant_type': 'client_credentials'}
            if user_id := self.credentials.get('user_id'):
                data['sub'] = user_id
            try:
                r = vendor_http.send(self._client, self.name, 'POST', TOKEN_URL, data=data,
                                     auth=(self.credentials['client_id'], self.credentials['client_secret']))
            except AtsRejected as exc:
                # an unknown client is a 400 or 401 at the token endpoint; both mean the credential is wrong
                if exc.code in ('ats_rejected', 'ats_not_found'):
                    raise AtsAuthFailed(f'Greenhouse did not issue a token. {exc}') from exc
                raise
            body = r.json()
            self._token = body['access_token']
            self._token_expires = time.time() + float(body.get('expires_in') or 300)
        return self._token

    def _call(self, method: str, url: str, **kwargs):
        wait = self._pause_until - time.time()
        if wait > vendor_http.MAX_INLINE_WAIT_S:
            raise AtsRateLimited(self.name, wait)
        if wait > 0:
            time.sleep(wait)
        r = vendor_http.send(self._client, self.name, method, url,
                             headers={'Authorization': f'Bearer {self._access_token()}'}, **kwargs)
        if r.headers.get('X-RateLimit-Remaining') == '0' and (reset := r.headers.get('X-RateLimit-Reset', '')).isdigit():
            self._pause_until = float(reset)
        return r

    def _list(self, path: str, params: dict):
        """Filters go on the first request only; after that the ``Link`` header's URL is used as it is."""
        url = f'{API_URL}/{path}'
        for _ in range(MAX_PAGES):
            r = self._call('GET', url, params=params)
            yield from r.json()
            url, params = r.links.get('next', {}).get('url'), None
            if not url:
                return
            parts = urlsplit(url)
            if parts.scheme != 'https' or parts.hostname != API_HOST:
                raise AtsRejected('Greenhouse returned a next-page link to another host.')
        raise too_many(self.name)

    # --- adapter ---------------------------------------------------------------
    def verify(self) -> None:
        self._call('GET', f'{API_URL}/jobs', params={'per_page': 1})

    def list_open_jobs(self) -> list[AtsJob]:
        return [AtsJob(str(j['id']), j['name']) for j in self._list('jobs', {'status': 'open', 'per_page': 500})
                if not j.get('is_template')]

    def get_job(self, job_id: str) -> AtsJob:
        job_id = check_external_id(job_id)
        job = next(iter(self._list('jobs', {'ids': job_id})), None)
        if job is None:
            raise AtsRejected('Greenhouse does not have that job.', 'ats_not_found', 404)
        # the description lives on the job's posts; the public one is preferred
        posts = list(self._list('job_posts', {'job_ids': job_id, 'per_page': 500}))
        post = max(posts, key=lambda p: (bool(p.get('live')), not p.get('internal'), bool(p.get('content'))), default={})
        return AtsJob(job_id, job['name'], html_to_text(post.get('content') or ''))

    def list_stages(self, job_id: str) -> list[AtsStage]:
        stages = self._list('job_interview_stages', {'job_ids': check_external_id(job_id), 'active': 'true', 'per_page': 500})
        return [AtsStage(str(s['id']), s['name']) for s in sorted(stages, key=lambda s: s.get('sort_order') or 0)]

    def list_candidates(self, job_id: str, stage_id: str) -> list[AtsCandidate]:
        applications = list(self._list('applications', {
            'job_ids': check_external_id(job_id), 'job_interview_stage_ids': check_external_id(stage_id),
            'status': 'in_process', 'prospect': 'false', 'per_page': 500}))
        ids = sorted({str(a['candidate_id']) for a in applications})
        people = {}
        for i in range(0, len(ids), MAX_IDS):
            for c in self._list('candidates', {'ids': ','.join(ids[i:i + MAX_IDS]), 'per_page': 500}):
                people[str(c['id'])] = c
        found = []
        for a in applications:
            c = people.get(str(a['candidate_id']), {})
            emails = c.get('email_addresses') or []
            email = next((e['value'] for e in emails if e.get('type') == 'personal'), emails[0]['value'] if emails else '')
            name = ' '.join(filter(None, (c.get('preferred_name') or c.get('first_name'), c.get('last_name'))))
            found.append(AtsCandidate(str(a['id']), str(a['candidate_id']), name, email))
        return found

    def write_result(self, *, candidate_id: str, application_id: str, text: str) -> None:
        self._call('POST', f'{API_URL}/notes', write=True, json={
            'candidate_id': int(candidate_id), 'application_id': int(application_id), 'body': text,
            'note_type': 'NOTE', 'visibility': 'private'})
