"""HTTP calls to a vendor: short retries in place, ``Retry-After``, and one error type per kind of failure.

The hosts are fixed per vendor and never taken from a user, so there is no SSRF surface here; redirects are not
followed and a pagination URL is only used if it points at the expected host (see the Greenhouse connector).
"""
from __future__ import annotations

import logging
import time
from email.utils import parsedate_to_datetime

import httpx

from .ats_errors import AtsAuthFailed, AtsPermissionDenied, AtsRateLimited, AtsRejected, AtsUnavailable

logger = logging.getLogger(__name__)

TIMEOUT_S = 20
ATTEMPTS = 3
#: Longer waits are handed to the job queue (or the caller) instead of blocking a thread.
MAX_INLINE_WAIT_S = 5.0


def new_client(**kwargs) -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT_S, follow_redirects=False, trust_env=False, **kwargs)


def retry_after_seconds(response: httpx.Response, fallback: float) -> float:
    value = response.headers.get('Retry-After', '').strip()
    if not value:
        return fallback
    try:
        return max(float(value), 0)
    except ValueError:
        pass
    try:
        return max(parsedate_to_datetime(value).timestamp() - time.time(), 0)
    except (TypeError, ValueError):
        return fallback


def vendor_message(response: httpx.Response) -> str:
    """The vendor's own words, if it sent any."""
    try:
        body = response.json()
    except ValueError:
        return ''
    if not isinstance(body, dict):
        return ''
    info = body.get('errorInfo') if isinstance(body.get('errorInfo'), dict) else {}
    value = body.get('message') or info.get('message') or body.get('error_description') or body.get('errors') or body.get('error') or ''
    return str(value)[:200]


def send(client: httpx.Client, vendor: str, method: str, url: str, *, write: bool = False, **kwargs) -> httpx.Response:
    """A successful response, or an ``AtsError``.

    ``write`` marks a call that creates something: it is only repeated when the vendor certainly did not act on it
    (429, or the connection was never made).
    """
    for attempt in range(1, ATTEMPTS + 1):
        backoff = float(2 ** (attempt - 1))
        try:
            r = client.request(method, url, **kwargs)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            error, wait = AtsUnavailable(f'Could not reach {vendor} ({type(exc).__name__}).', retry_safe=True), backoff
        except httpx.HTTPError as exc:
            note = ' It may or may not have received the request.' if write else ''
            error, wait = AtsUnavailable(f'{vendor} did not answer ({type(exc).__name__}).{note}', retry_safe=not write), backoff
        else:
            if r.is_success:
                return r
            logger.info('ats call failed', extra={'vendor': vendor, 'method': method, 'path': r.request.url.path, 'status': r.status_code})
            said = vendor_message(r)
            detail = f' {vendor} said: {said}' if said else ''
            if r.status_code == 429:
                wait = retry_after_seconds(r, backoff)
                error = AtsRateLimited(vendor, wait)
            elif r.status_code >= 500:
                wait = retry_after_seconds(r, backoff)
                error = AtsUnavailable(f'{vendor} answered HTTP {r.status_code}.{detail}', retry_safe=not write)
                error.retry_after = wait
            elif r.status_code == 401:
                raise AtsAuthFailed(f'{vendor} did not accept the credentials.{detail}')
            elif r.status_code == 403:
                raise AtsPermissionDenied(f'{vendor} does not allow this with these credentials.{detail}')
            elif r.status_code == 404:
                raise AtsRejected(f'{vendor} does not have that record.{detail}', 'ats_not_found', 404)
            else:
                raise AtsRejected(f'{vendor} rejected the request (HTTP {r.status_code}).{detail}')
        if attempt == ATTEMPTS or not error.retry_safe or wait > MAX_INLINE_WAIT_S:
            raise error
        time.sleep(wait)
    raise AssertionError('unreachable')
