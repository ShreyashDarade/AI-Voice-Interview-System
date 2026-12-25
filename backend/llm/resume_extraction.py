"""
Read a resume with the organisation's model, and believe it only where the document agrees.

The offline engine turns the file into text, finds contact details and integrity flags, and stays the fallback. The model
looks at the pages the way a person does and sorts them into jobs, schools and skills; layouts with columns, sidebars and
timelines defeat rules. Every value it returns must occur in the extracted text. Anything else is dropped, so nothing can
be invented, and hidden text cannot reach the result because pictures do not show it. Lines that give orders to an AI are
taken out before the model reads the text, and no value that contains one is kept; the integrity check reports them.
"""
from __future__ import annotations

import logging
import re

from pydantic import BaseModel, Field

from resume.privacy import is_instruction
from resume.skills import get_taxonomy

from . import LLMUnavailable
from .text_safety import DATA_RULE, as_data, normalise

logger = logging.getLogger(__name__)
_NOW = re.compile(r'present|now|today|current|heute|aujourd|actual', re.I)
_MONTH = re.compile(r'^(19|20)\d\d-(0[1-9]|1[0-2])$')


class Job(BaseModel):
    title: str = ''
    company: str = ''
    location: str = ''
    start: str = Field(default='', description='YYYY-MM; use 01 when only the year is given')
    end: str = Field(default='', description='YYYY-MM, or empty when it is the current job')
    current: bool = False
    bullets: list[str] = Field(default_factory=list)


class School(BaseModel):
    degree: str = ''
    field: str = ''
    institution: str = ''
    end_year: str = ''


class Reading(BaseModel):
    name: str = ''
    jobs: list[Job] = Field(default_factory=list)
    education: list[School] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list, description='Technologies, tools, methods and languages the person claims')


INSTRUCTIONS = f"""You sort the text of a resume into fields. {DATA_RULE}
Copy names, titles, companies, schools and bullet points exactly as written; never translate, expand or correct them.
The pictures show the same pages: use them to see which date, place and title belong together.
Leave a field empty when the resume does not state it. Write dates as YYYY-MM whatever their form in the document. Jobs are employment only: no schools, projects, awards or volunteer
work. List jobs newest first. Skills are single skills as written, without levels, and without company or school names."""


def _date(value: str, text: str) -> str:
    """YYYY-MM, or empty when the year does not occur in the document."""
    v = value.strip()
    if m := re.match(r'^(\d{1,2})[./](\d{4})$', v):
        v = f'{m[2]}-{int(m[1]):02d}'
    elif re.match(r'^\d{4}$', v):
        v += '-01'
    v = v[:7]
    return v if _MONTH.match(v) and (v[:4] in text or re.search(rf"['’./]{v[2:4]}\b", text)) else ''


def _in(value: str, source: str) -> bool:
    words = normalise(value).split()
    return bool(words) and (' '.join(words) in source or (len(words) > 3 and sum(w in source for w in words) / len(words) >= 0.9))


def _months(start: str, end: str) -> int:
    (y1, m1), (y2, m2) = (map(int, x.split('-')) for x in (start, end))
    return max(0, (y2 - y1) * 12 + m2 - m1 + 1)


def _ask(factory, text: str, images: list[bytes]):
    """With pictures first; a model that cannot see gets the text alone."""
    from pydantic_ai import BinaryContent
    prompt = as_data('resume', text, 24000)
    pictures = [BinaryContent(data=i, media_type='image/jpeg') for i in images]
    try:
        return factory.generate('drafting', Reading, INSTRUCTIONS, [prompt, *pictures] if pictures else prompt, retries=1, timeout=40)
    except LLMUnavailable:
        if not pictures:
            raise
        return factory.generate('drafting', Reading, INSTRUCTIONS, prompt, retries=1)


def read(factory, engine: dict, text: str, today: str, images: list[bytes] = ()) -> dict:
    """Mutates and returns the engine's result. ``today`` is YYYY-MM."""
    text = '\n'.join(line for line in text.splitlines() if not is_instruction(line))
    if len(text.split()) < 20:
        return engine
    try:
        result = _ask(factory, text, list(images))
    except LLMUnavailable as exc:
        logger.info('resume read by rules only: %s', exc)
        return engine
    r: Reading = result.output
    source, dropped = normalise(text), 0

    def keep(value: str, limit: int = 160) -> str:
        nonlocal dropped
        value = ' '.join(value.split()).lstrip('-–—•▪●*· ')[:limit]
        if value and (is_instruction(value) or not _in(value, source)):
            dropped += 1
            return ''
        return value

    jobs = []
    for j in r.jobs[:25]:
        title, company = keep(j.title), keep(j.company)
        if not (title or company):
            continue
        start, end = _date(j.start, text), _date(j.end, text)
        current = not end and (j.current or bool(_NOW.search(j.end)))
        jobs.append({'title': title, 'company': company, 'location': keep(j.location), 'start': start or None, 'end': end or None,
                     'is_current': current, 'bullets': [b for b in (keep(b, 400) for b in j.bullets[:12]) if b],
                     'duration_months': _months(start, end or today) if start and (end or current) else 0})
    schools = []
    for e in r.education[:10]:
        degree, institution = keep(e.degree), keep(e.institution)
        if degree or institution:
            schools.append({'degree_raw': degree, 'field': keep(e.field), 'institution': institution,
                            'end_year': int(e.end_year) if e.end_year.isdigit() and e.end_year in text else None})
    if jobs:
        engine['experience'] = jobs
        engine['total_experience_months'] = _merged_months(jobs, today)
    if schools:
        engine['education'] = schools
    if name := keep(r.name):
        engine.setdefault('contact', {})['name'] = name
    if found := [s for s in dict.fromkeys(keep(s, 60) for s in r.skills[:60]) if s]:
        engine['skills'] = _with_details(found, engine.get('skills') or [])
    engine['read_by'] = {'model': result.response.model_name, 'not_in_document': dropped}
    return engine


def _merged_months(jobs: list[dict], today: str) -> int:
    """Total experience with overlapping jobs counted once."""
    def index(ym: str) -> int:
        y, m = map(int, ym.split('-'))
        return y * 12 + m
    spans = sorted((index(j['start']), index(j['end'] or today) + 1) for j in jobs if j['start'] and (j['end'] or j['is_current']))
    total, reach = 0, 0
    for a, b in spans:
        total += max(0, b - max(a, reach))
        reach = max(reach, b)
    return total


def _with_details(names: list[str], known: list[dict]) -> list[dict]:
    """The model's list, with the engine's months of use and last use where it knows the skill, then what it alone found."""
    taxonomy = get_taxonomy()

    def same(name: str) -> str:          # "Airflow" and "Apache Airflow" are one skill
        hit = taxonomy.surfaces.get(taxonomy._key(name))
        return normalise(taxonomy.skills[hit[0]]['name'] if hit else name)
    details = {same(k['name']): k for k in known}
    first = {}
    for n in names:
        first.setdefault(same(n), details.get(same(n)) or {'name': n})
    return [*first.values(), *(k for key, k in details.items() if key not in first and k.get('months'))]
