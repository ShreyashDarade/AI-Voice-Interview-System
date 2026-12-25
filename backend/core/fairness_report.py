"""
Adverse-impact figures for the hiring team's own audit (the arithmetic NYC Local Law 144 and the US four-fifths rule use).

    selection rate = advanced / decided          impact ratio = selection rate / highest selection rate

Answers are voluntary and are never shown next to a candidate. Groups below ``MIN_GROUP`` are withheld: small numbers
identify people and prove nothing. This is arithmetic, not an independent audit.

Totals can still give a person away when two of them are compared: before and after one answer, with and without one job, or before and
after changing one decision. So there are no filters, only interviews that were held to the end count (a team can start and end others by itself),
and the figures stay as they are until ``STEP`` more people have answered and been decided on, and at least ``DAYS`` days. What remains: a team
that holds whole interviews with invented people could still narrow the figures down. docs/COMPLIANCE.md says so.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from django.db import transaction
from django.db.models import Exists, Max, OuterRef, Subquery
from django.utils import timezone

from proctoring.models import Tenant

from .models import FairnessAnswer, FairnessRelease, HumanReview, Interview

MIN_GROUP, STEP, DAYS = 5, 10, 7
DIMENSIONS = {'sex': 'Sex', 'ethnicity': 'Race or ethnicity', 'age_band': 'Age'}


def build(tenant) -> dict:
    """The latest release, after making a new one when enough people have come in."""
    decided = FairnessAnswer.objects.filter(interview__tenant=tenant, interview__status=Interview.Status.COMPLETED).filter(Exists(HumanReview.objects.filter(interview=OuterRef('interview'))))
    with transaction.atomic():
        Tenant.objects.select_for_update().get(pk=tenant.pk)
        last = FairnessRelease.objects.filter(tenant=tenant).order_by('-created_at').first()
        new = decided.filter(created_at__gt=last.last_answer_at) if last else decided
        if new.count() >= STEP and (last is None or timezone.now() - last.created_at >= timedelta(days=DAYS)):
            last = FairnessRelease.objects.create(tenant=tenant, answers=decided.count(), last_answer_at=new.aggregate(m=Max('created_at'))['m'],
                                                  totals=_totals(decided))
    head = {'min_group': MIN_GROUP, 'step': STEP}
    return {**head, 'answers': last.answers, 'released_at': last.created_at, 'dimensions': last.totals} if last else {**head, 'answers': 0, 'released_at': None, 'dimensions': []}


def _totals(answers) -> list[dict]:
    latest = HumanReview.objects.filter(interview=OuterRef('interview')).order_by('-created_at').values('decision')[:1]
    rows = list(answers.annotate(decision=Subquery(latest)).values_list('sex', 'ethnicity', 'age_band', 'decision', 'interview__scorecard__overall'))
    return [{'key': k, 'label': label, **_dimension(rows, i)} for i, (k, label) in enumerate(DIMENSIONS.items())]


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
