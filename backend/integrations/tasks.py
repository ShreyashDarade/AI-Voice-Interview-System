"""Background jobs: importing candidates and writing results back."""
from __future__ import annotations

from procrastinate import BaseRetryStrategy, RetryDecision
from procrastinate.contrib.django import app

from . import import_services, result_push_services
from .ats_errors import AtsError

ATTEMPTS = 6


def retry_wait(exc: BaseException, attempts: int) -> int | None:
    """Seconds before the next try, or None to give up. ``attempts`` counts the runs finished before this one."""
    if not isinstance(exc, AtsError) or not exc.retry_safe or attempts + 1 >= ATTEMPTS:
        return None
    # 10 s, 30 s, 90 s, 4.5 min, 13.5 min, and never sooner than the vendor asked
    return int(max(exc.retry_after + 1, 10 * 3 ** attempts))


class VendorRetry(BaseRetryStrategy):
    def get_retry_decision(self, *, exception, job):
        wait = retry_wait(exception, job.attempts)
        return None if wait is None else RetryDecision(retry_in={'seconds': wait})


@app.task(name='ats.import_candidates', queue='default', pass_context=True, retry=VendorRetry())
def import_candidates(context, link_id: str):
    try:
        import_services.run_candidate_import(link_id)
    except Exception as exc:
        import_services.record_import_failure(link_id, exc, will_retry=retry_wait(exc, context.job.attempts) is not None)
        raise


@app.task(name='ats.push_result', queue='webhooks', pass_context=True, retry=VendorRetry())
def push_result(context, link_id: str):
    try:
        result_push_services.run_result_push(link_id)
    except Exception as exc:
        result_push_services.record_push_failure(link_id, exc, will_retry=retry_wait(exc, context.job.attempts) is not None)
        raise
