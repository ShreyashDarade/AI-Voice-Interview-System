"""Background jobs about whole spaces."""
from __future__ import annotations

import logging

from procrastinate import RetryStrategy
from procrastinate.contrib.django import app

from core.models import Interview, Resume
from proctoring import services as proctor
from proctoring.models import Tenant

logger = logging.getLogger(__name__)


@app.task(name='spaces.erase', queue='maintenance', retry=RetryStrategy(max_attempts=5, exponential_wait=30))
def erase_space(tenant_id: str):
    """Files first, then rows, so that a run that was interrupted can be repeated."""
    tenant = Tenant.objects.filter(pk=tenant_id, is_active=False).first()
    if tenant is None:
        return
    for i in Interview.objects.filter(tenant=tenant).select_related('proctor_session').iterator(chunk_size=100):
        proctor.delete_session_data(i.proctor_session)
    for r in Resume.objects.filter(tenant=tenant).iterator(chunk_size=100):
        r.file.delete(save=False)
        r.delete()
    tenant.delete()
    logger.info('space erased', extra={'tenant': tenant_id})
