"""Ashby API, version 2026-01-01. https://developers.ashbyhq.com

RPC style (``POST /category.method``), API key as the Basic-auth user name, cursor pagination, 1000 requests a
minute per key. A failure can arrive as HTTP 200 with ``success: false``. The key needs jobsRead, candidatesRead,
candidatesWrite and interviewsRead.
"""
from __future__ import annotations

from . import vendor_http
from .ats_adapter import (MAX_PAGES, WEBHOOK_SECRET, AtsAdapter, AtsCandidate, AtsJob, AtsStage, CredentialField,
                          check_external_id, too_many)
from .ats_errors import AtsPermissionDenied, AtsRejected

API_URL = 'https://api.ashbyhq.com'
API_VERSION = '2026-01-01'


class AshbyAdapter(AtsAdapter):
    name = 'Ashby'
    fields = (CredentialField('api_key', 'API key', help='Needs jobs, candidates (read and write) and interviews.'),
              WEBHOOK_SECRET)

    def __init__(self, credentials: dict):
        super().__init__(credentials)
        self._client = vendor_http.new_client(base_url=API_URL, auth=(credentials['api_key'], ''), headers={
            'Accept': 'application/json; version=1', 'Ashby-Version': API_VERSION})

    def _call(self, endpoint: str, body: dict, *, write: bool = False) -> dict:
        response = vendor_http.send(self._client, self.name, 'POST', f'/{endpoint}', json=body, write=write)
        data = response.json()
        if not data.get('success'):
            said = vendor_http.vendor_message(response) or 'no reason given'
            raise AtsRejected(f'Ashby rejected {endpoint}: {said}')
        return data

    def _list(self, endpoint: str, body: dict):
        cursor = None
        for _ in range(MAX_PAGES):
            page = self._call(endpoint, {**body, 'limit': 100, **({'cursor': cursor} if cursor else {})})
            yield from page['results']
            if not page.get('moreDataAvailable'):
                return
            cursor = page['nextCursor']
        raise too_many(self.name)

    def verify(self) -> None:
        self._call('job.list', {'limit': 1})

    def list_open_jobs(self) -> list[AtsJob]:
        return [AtsJob(j['id'], j['title']) for j in self._list('job.list', {'status': ['Open']})]

    def get_job(self, job_id: str) -> AtsJob:
        job = self._call('job.info', {'id': check_external_id(job_id)})['results']
        posting = {}
        if ids := job.get('jobPostingIds'):
            try:
                posting = self._call('jobPosting.info', {'jobPostingId': ids[0]})['results']
            except AtsPermissionDenied:
                pass                        # the job can be imported without its advert text
        return AtsJob(job['id'], job['title'], (posting.get('descriptionPlain') or '').strip(),
                      posting.get('departmentName') or '', posting.get('locationName') or '')

    def list_stages(self, job_id: str) -> list[AtsStage]:
        job = self._call('job.info', {'id': check_external_id(job_id)})['results']
        plans = job.get('interviewPlanIds') or list(filter(None, [job.get('defaultInterviewPlanId')]))
        stages = {}
        for plan in plans:
            found = self._call('interviewStage.list', {'interviewPlanId': plan})['results']
            for s in sorted(found, key=lambda s: s.get('orderInInterviewPlan') or 0):
                stages[s['id']] = AtsStage(s['id'], s['title'])
        return list(stages.values())

    def list_candidates(self, job_id: str, stage_id: str) -> list[AtsCandidate]:
        check_external_id(stage_id)
        found = []
        # application.list filters by job and status; the stage is filtered here
        for a in self._list('application.list', {'jobId': check_external_id(job_id), 'status': 'Active'}):
            if (a.get('currentInterviewStage') or {}).get('id') != stage_id:
                continue
            person = a.get('candidate') or {}
            found.append(AtsCandidate(a['id'], person.get('id') or '', person.get('name') or '',
                                      (person.get('primaryEmailAddress') or {}).get('value') or ''))
        return found

    def write_result(self, *, candidate_id: str, application_id: str, text: str) -> None:
        self._call('candidate.createNote', {'candidateId': candidate_id, 'note': text, 'sendNotifications': False}, write=True)
