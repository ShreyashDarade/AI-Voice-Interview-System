"""What a customer's keys were used for, and the daily limit they can set."""
from __future__ import annotations

from datetime import timedelta

from django.db.models import F, Sum
from django.utils import timezone

from .models import AiChoice, AiKey, AiUsage


def record(tenant_id, provider: str, purpose: str, *, input_tokens: int = 0, output_tokens: int = 0, seconds: int = 0) -> None:
    now = timezone.now()
    row, _ = AiUsage.objects.get_or_create(tenant_id=tenant_id, day=now.date(), provider=provider, purpose=purpose)
    AiUsage.objects.filter(pk=row.pk).update(calls=F('calls') + 1, input_tokens=F('input_tokens') + max(0, input_tokens or 0),
                                             output_tokens=F('output_tokens') + max(0, output_tokens or 0), seconds=F('seconds') + max(0, seconds))
    AiKey.objects.filter(tenant_id=tenant_id, provider=provider).update(last_used_at=now)


def key_refused(tenant_id, provider: str) -> None:
    """The provider no longer accepts the key (revoked, expired, reported as leaked). It is not tried again until it is checked."""
    AiKey.objects.filter(tenant_id=tenant_id, provider=provider, rejected_at=None).update(rejected_at=timezone.now())


def minutes_left(tenant_id) -> int | None:
    """Interview minutes left today, or None without a limit."""
    limit = AiChoice.objects.filter(tenant_id=tenant_id).values_list('daily_interview_minutes', flat=True).first()
    if limit is None:
        return None
    used = AiUsage.objects.filter(tenant_id=tenant_id, day=timezone.now().date(), purpose='voice').aggregate(s=Sum('seconds'))['s'] or 0
    return max(0, limit - used // 60)


def summary(tenant_id, days: int = 30) -> list[dict]:
    rows = AiUsage.objects.filter(tenant_id=tenant_id, day__gt=timezone.now().date() - timedelta(days=days)).values('provider', 'purpose').annotate(
        n=Sum('calls'), i=Sum('input_tokens'), o=Sum('output_tokens'), s=Sum('seconds')).order_by('provider', 'purpose')
    return [{'provider': r['provider'], 'purpose': r['purpose'], 'calls': r['n'], 'input_tokens': r['i'], 'output_tokens': r['o'], 'minutes': round(r['s'] / 60)} for r in rows]
