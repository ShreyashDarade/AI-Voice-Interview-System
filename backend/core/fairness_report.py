"""
Adverse-impact figures for the hiring team's own audit (the arithmetic NYC Local Law 144 and the US four-fifths rule use).

    selection rate = advanced / decided          impact ratio = selection rate / highest selection rate

Answers are voluntary and are never shown next to a candidate. Groups below ``MIN_GROUP`` are withheld: small numbers
identify people and prove nothing. This is arithmetic, not an independent audit.
"""
from __future__ import annotations

from collections import defaultdict

from django.db.models import OuterRef, Subquery

from .models import FairnessAnswer, HumanReview

MIN_GROUP = 5
DIMENSIONS = {'sex': 'Sex', 'ethnicity': 'Race or ethnicity', 'age_band': 'Age'}


def build(tenant, since, job_id=None) -> dict:
    latest = HumanReview.objects.filter(interview=OuterRef('interview')).order_by('-created_at').values('decision')[:1]
    rows = FairnessAnswer.objects.filter(interview__tenant=tenant, interview__created_at__gte=since)
    if job_id:
        rows = rows.filter(interview__job_id=job_id)
    rows = list(rows.annotate(decision=Subquery(latest)).values_list('sex', 'ethnicity', 'age_band', 'decision', 'interview__scorecard__overall'))
    return {'min_group': MIN_GROUP, 'answers': len(rows),
            'dimensions': [{'key': k, 'label': label, **_dimension(rows, i)} for i, (k, label) in enumerate(DIMENSIONS.items())]}


def _dimension(rows, column: int) -> dict:
    groups: dict[str, dict] = defaultdict(lambda: {'n': 0, 'decided': 0, 'advanced': 0, 'scores': []})
    for row in rows:
        if not row[column]:
            continue
        g = groups[row[column]]
        g['n'] += 1
        g['decided'] += row[3] is not None
        g['advanced'] += row[3] == 'advance'
        if row[4] is not None:
            g['scores'].append(row[4])
    shown = {k: g for k, g in groups.items() if g['decided'] >= MIN_GROUP}
    rates = {k: g['advanced'] / g['decided'] for k, g in shown.items()}
    best = max(rates.values(), default=0)
    return {'withheld': len(groups) - len(shown), 'groups': [
        {'group': k, 'decided': g['decided'], 'advanced': g['advanced'], 'selection_rate': round(rates[k], 3),
         'impact_ratio': round(rates[k] / best, 3) if best else None,
         'average_score': round(sum(g['scores']) / len(g['scores']), 2) if g['scores'] else None}
        for k, g in sorted(shown.items(), key=lambda kv: -rates[kv[0]])]}
