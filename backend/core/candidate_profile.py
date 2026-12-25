"""Everything a hiring team knows about one person, across all their interviews: scores, answers, and what the camera and browser noted."""
from __future__ import annotations

from collections import defaultdict

from django.db.models import Count, Max

from proctoring.models import Evidence

from .models import Interview


def people(tenant, q: str = '') -> list[dict]:
    """One row per e-mail address, the most recent first."""
    qs = Interview.objects.filter(tenant=tenant).exclude(candidate_email='')
    if q:
        qs = qs.filter(candidate_name__icontains=q) | qs.filter(candidate_email__icontains=q)
    rows = qs.values('candidate_email').annotate(n=Count('id', distinct=True), last=Max('created_at')).order_by('-last')[:200]
    # one row per person, and only the columns the list shows: descriptions and plans are long
    newest = {i.candidate_email: i for i in Interview.objects.filter(tenant=tenant, candidate_email__in=[r['candidate_email'] for r in rows])
              .order_by('candidate_email', '-created_at').distinct('candidate_email').select_related('job', 'scorecard')
              .only('candidate_email', 'candidate_name', 'job__title', 'scorecard__overall')}
    return [{'email': r['candidate_email'], 'name': newest[r['candidate_email']].candidate_name, 'interviews': r['n'], 'last': r['last'],
             'job': newest[r['candidate_email']].job.title if newest[r['candidate_email']].job else '',
             'overall': getattr(getattr(newest[r['candidate_email']], 'scorecard', None), 'overall', None)} for r in rows]


def profile(tenant, email: str) -> dict | None:
    from proctoring.services import _attention
    found = list(Interview.objects.filter(tenant=tenant, candidate_email__iexact=email).select_related('job', 'scorecard', 'resume', 'proctor_session')
                 .prefetch_related('scorecard__scores', 'reviews').order_by('-created_at')[:50])
    if not found:
        return None
    skills: dict[str, list[float]] = defaultdict(list)
    noted: dict[str, dict] = {}
    interviews = []
    for i in found:
        card, s = getattr(i, 'scorecard', None), i.proctor_session
        for c in card.scores.all() if card else ():
            if c.score is not None:
                skills[c.competency].append(c.score)
        counts = {r['kind']: r['n'] for r in s.events.filter(counted=True).values('kind').annotate(n=Count('id'))}
        for kind, n in counts.items():
            row = noted.setdefault(kind, {'kind': kind, 'times': 0, 'interviews': 0})
            row['times'] += n
            row['interviews'] += 1
        answers = card.answers if card else []
        review = next(iter(i.reviews.all()), None)
        interviews.append({
            'id': str(i.id), 'job': i.job.title if i.job else '', 'at': i.start_time or i.created_at, 'status': i.status, 'minutes': round((i.duration_seconds or 0) / 60),
            'overall': card.overall if card else None, 'summary': card.summary if card else '', 'strengths': card.strengths if card else [], 'concerns': card.concerns if card else [],
            'answered': {k: sum(a.get('status') == k for a in answers) for k in ('answered', 'partly', 'not_answered')} if answers else None,
            'verdict': s.verdict, 'attention': _attention(s), 'noted': counts, 'decision': review.decision if review else None, 'session': str(s.id)})
    pictures = Evidence.objects.filter(session__interview__in=found).exclude(event=None).select_related('event').order_by('-created_at')[:60]
    resume = next((i.resume for i in found if i.resume), None)
    return {
        'email': found[0].candidate_email, 'name': found[0].candidate_name, 'interviews': interviews,
        'skills': sorted(({'name': k, 'average': round(sum(v) / len(v), 1), 'times': len(v)} for k, v in skills.items()), key=lambda r: -r['average']),
        'noted': sorted(noted.values(), key=lambda r: -r['times']),
        'pictures': [{'id': str(e.id), 'session': str(e.session_id), 'kind': e.event.kind, 'at': e.created_at, 'source': e.source, 'box': e.event.details.get('bbox') if e.source == 'camera' else None} for e in pictures],
        'resume': resume and {'id': str(resume.id), 'filename': resume.original_filename, 'skills': resume.skills[:24], 'experience_years': resume.experience_years},
    }
