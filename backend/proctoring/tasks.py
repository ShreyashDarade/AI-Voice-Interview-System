"""Background jobs (run by ``manage.py procrastinate worker``)."""
from __future__ import annotations

import logging

from django.conf import settings
from django.db import connection
from procrastinate import RetryStrategy
from procrastinate.contrib.django import app
from procrastinate.jobs import Status

from . import services, webhooks

logger = logging.getLogger(__name__)
_ATTEMPTS = settings.PROCTOR['WEBHOOK_MAX_ATTEMPTS']
MAX_RESCUES = 10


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
        logger.info('sweep paused=%(paused)s expired=%(expired)s overdue=%(overdue)s', stats)


@app.periodic(cron='* * * * *')
@app.task(name='jobs.rescue', queue='realtime', queueing_lock='jobs.rescue', pass_context=True)
async def rescue_jobs(context, timestamp: int):
    """A worker that was killed leaves its jobs marked as running. They start again, at most a few times: one of them may be what killed it."""
    jobs = context.app.job_manager
    for job in await jobs.get_stalled_jobs(seconds_since_heartbeat=60):
        if job.attempts < MAX_RESCUES:
            logger.warning('starting job %s (%s) again: its worker is gone', job.id, job.task_name)
            await jobs.retry_job(job)
        else:
            logger.error('giving up on job %s (%s): it was interrupted %s times', job.id, job.task_name, job.attempts)
            await jobs.finish_job(job, status=Status.FAILED, delete_job=False)


@app.periodic(cron='15 3 * * *')
@app.task(name='proctoring.purge', queue='maintenance', queueing_lock='proctoring.purge')
def purge(timestamp: int):
    """Delete evidence, recordings, sessions and resumes past their retention date."""
    logger.info('purge %s', services.purge_expired())
    with connection.cursor() as c:
        # yesterday's answers to repeated requests, counters that have run out, and jobs that have ended (their arguments can name people)
        c.execute("DELETE FROM accounts_idempotentrequest WHERE created_at < now() - interval '1 day'")
        c.execute('DELETE FROM django_cache WHERE expires < now()')
        c.execute("DELETE FROM hiring_lettercount WHERE day < current_date - 2")
        c.execute("DELETE FROM procrastinate_jobs WHERE status IN ('succeeded', 'failed', 'cancelled', 'aborted') AND coalesce(scheduled_at, now() - interval '8 days') < now() "
                  "AND id IN (SELECT job_id FROM procrastinate_events GROUP BY job_id HAVING max(at) < now() - interval '7 days')")
