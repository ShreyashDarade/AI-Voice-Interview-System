"""Resume ingestion: hardened parse -> model fields. The only place the Django models meet the resume engine."""
from __future__ import annotations

import os
import re
import tempfile
import threading
import unicodedata
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from core.db_release import hand_back_connection
from core.models import Resume
from llm import resume_extraction
from llm.model_factory import ModelFactory
from resume import (EmptyResume, EncryptedFile, FileTooLarge, MaliciousFile, ParseTimeout, ResumeParseError, TooManyPages,
                    UnsupportedFormat, parse_resume_isolated, similarity)
from resume.plan import ProbePlan, ProbeTopic, VerificationClaim

#: Each parser is a process of its own with up to 3 GB; a rush of uploads waits instead of exhausting the server.
_parsers = threading.BoundedSemaphore(4)
WAIT_FOR_PARSER_S = 40


class TooBusy(ResumeParseError):
    pass


#: engine error -> (http status, machine code)
ERRORS = {
    TooBusy: (503, 'busy'),
    UnsupportedFormat: (415, 'unsupported_format'), FileTooLarge: (413, 'file_too_large'),
    MaliciousFile: (422, 'unsafe_file'), EncryptedFile: (422, 'encrypted_file'), TooManyPages: (413, 'too_many_pages'),
    EmptyResume: (422, 'no_text'), ParseTimeout: (504, 'parse_timeout'),
}
NEAR_DUPLICATE = 0.92


#: web pages are kept as text, so that opening one runs nothing
ENDINGS = {'pdf': '.pdf', 'docx': '.docx', 'odt': '.odt', 'rtf': '.rtf', 'txt': '.txt', 'md': '.md', 'tex': '.tex', 'html': '.html.txt', 'png': '.png', 'jpg': '.jpg'}


def _safe_stem(name: str) -> str:
    stem = re.sub(r'[^\w .()+-]', '_', unicodedata.normalize('NFC', Path(name.replace('\\', '/')).name))
    return (stem.rsplit('.', 1)[0].replace('.', '_').strip(' _') or 'resume')[:120]


def error_for(exc: ResumeParseError) -> tuple[int, str]:
    return next((v for cls, v in ERRORS.items() if isinstance(exc, cls)), (422, 'unparsable'))


def ingest(upload, tenant) -> Resume:
    """Parse an uploaded file and store it. Raises ``ResumeParseError``; nothing is stored in that case."""
    fd, tmp = tempfile.mkstemp(suffix=Path(upload.name).suffix.lower())
    try:
        with os.fdopen(fd, 'wb') as f:
            for chunk in upload.chunks():
                f.write(chunk)
        hand_back_connection()
        if not _parsers.acquire(timeout=WAIT_FOR_PARSER_S):
            raise TooBusy('Many resumes are being read right now. Please try again in a minute.')
        try:
            # a throw-away process with a hard timeout: a hostile file cannot hang or crash the server
            engine = parse_resume_isolated(tmp, upload.name, include_text=True, include_images=True)
        finally:
            _parsers.release()
    finally:
        os.unlink(tmp)
    text, images = engine.pop('text', ''), engine.pop('images', [])
    engine = resume_extraction.read(ModelFactory(tenant), engine, text, f'{timezone.now():%Y-%m}', images)
    # The name comes from a stranger, and a recruiter opens the file: its ending says what the content is, not what the sender calls it.
    ending = ENDINGS.get((engine.get('source') or {}).get('format', ''), '.bin')
    r = Resume(tenant=tenant, original_filename=_safe_stem(upload.name) + ending, raw_text=text,
               retention_until=timezone.now() + timedelta(days=tenant.evidence_retention_days or settings.PROCTOR['SESSION_RETENTION_DAYS']))
    _fill(r, engine)
    upload.seek(0)
    r.file.save(f'{r.id}{ending}', upload, save=False)
    r.save()
    return r


def _fill(r: Resume, engine: dict) -> None:
    contact, integrity, plan = engine.get('contact') or {}, engine.get('integrity') or {}, engine.get('probe_plan') or {}
    names = dict.fromkeys(s['name'] for s in [*engine.get('skills', []), *engine.get('soft_skills', [])])
    r.candidate_name = (contact.get('name') or '')[:255]
    r.email = (contact.get('email') or '')[:254]
    r.phone = (contact.get('phone') or '')[:50]
    r.experience_years = min(round(engine.get('total_experience_months', 0) / 12, 1), 50)
    r.skills = list(names)
    r.education = [{'degree': ' in '.join(x for x in (e.get('degree_raw', ''), e.get('field', '')) if x),
                    'institution': e.get('institution', ''), 'year': str(e.get('end_year') or e.get('start_year') or ''),
                    'level': e.get('degree_level', '')} for e in engine.get('education', [])]
    r.work_history = [{'title': e.get('title', ''), 'company': e.get('company', ''), 'location': e.get('location', ''),
                       'start': e.get('start'), 'end': e.get('end'), 'is_current': e.get('is_current', False),
                       'duration_months': e.get('duration_months', 0), 'bullets': e.get('bullets', [])}
                      for e in engine.get('experience', [])]
    r.parse_schema_version = engine.get('schema_version', '')
    r.parse_confidence = float(engine.get('overall_confidence') or 0)
    r.integrity, r.probe_plan = integrity, plan
    fp = integrity.get('fingerprint') or {}
    r.content_sha256, r.simhash = fp.get('text_sha256', ''), fp.get('simhash', '')
    r.parsed_data = {'engine': {k: v for k, v in engine.items() if k not in ('integrity', 'probe_plan')},
                     'probe_prompt': _probe_prompt(plan)}


def _probe_prompt(d: dict) -> str:
    if not d:
        return ''
    return ProbePlan(seniority=d.get('seniority', 'fresher'), topics=[ProbeTopic(**t) for t in d.get('topics', [])],
                     verification_claims=[VerificationClaim(**c) for c in d.get('verification_claims', [])],
                     total_experience_months=d.get('total_experience_months', 0),
                     integrity_notes=d.get('integrity_notes', [])).to_prompt_context()


def find_duplicates(r: Resume) -> dict[str, list[str]]:
    others = Resume.objects.filter(tenant_id=r.tenant_id).exclude(pk=r.pk)
    exact = list(others.filter(content_sha256=r.content_sha256).values_list('id', flat=True)[:10]) if r.content_sha256 else []
    near = [rid for rid, sh in others.exclude(simhash='').values_list('id', 'simhash')[:1000]
            if rid not in exact and similarity({'simhash': r.simhash}, {'simhash': sh}) >= NEAR_DUPLICATE] if r.simhash else []
    return {'exact': [str(i) for i in exact], 'near': [str(i) for i in near[:10]]}
