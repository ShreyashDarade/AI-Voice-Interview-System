"""Background jobs (run by ``manage.py procrastinate worker``)."""
from __future__ import annotations

import logging

from django.conf import settings
from procrastinate import RetryStrategy
from procrastinate.contrib.django import app

from . import services, webhooks

logger = logging.getLogger(__name__)
_ATTEMPTS = settings.PROCTOR['WEBHOOK_MAX_ATTEMPTS']


# waits of 4, 16, 64, 256 ... seconds; the queue holds the state, so a slow receiver delays nobody else
@app.task(name='webhooks.deliver', queue='webhooks', pass_context=True,
          retry=RetryStrategy(max_attempts=_ATTEMPTS, exponential_wait=4, retry_exceptions={webhooks.DeliveryFailed}))
def deliver_webhook(context, delivery_id: str):
    # job.attempts counts finished attempts, and the first run plus _ATTEMPTS retries are allowed
    webhooks.deliver(delivery_id, last_attempt=context.job.attempts >= _ATTEMPTS)


@app.periodic(cron='*/10 * * * * *')
@app.task(name='proctoring.sweep', queue='realtime', queueing_lock='proctoring.sweep', lock='proctoring.sweep')
def sweep_sessions(timestamp: int):
    """Pause silent sessions and expire abandoned ones."""
    stats = services.expire_stale()
    if any(stats.values()):
        logger.info('sweep paused=%(paused)s expired=%(expired)s', stats)


@app.periodic(cron='15 3 * * *')
@app.task(name='proctoring.purge', queue='maintenance', queueing_lock='proctoring.purge')
def purge(timestamp: int):
    """Delete evidence, recordings, sessions and resumes past their retention date."""
    logger.info('purge %s', services.purge_expired())
