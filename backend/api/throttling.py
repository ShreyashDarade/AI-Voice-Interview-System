"""Rate limits per caller. Signed-in users, API keys and candidates are limited too, not only anonymous requests."""
import logging

from django.db import connection, transaction
from redis.exceptions import RedisError
from rest_framework.throttling import ScopedRateThrottle, SimpleRateThrottle

logger = logging.getLogger(__name__)


def open_when_down(check, request, view) -> bool:
    """Losing the counter store must not take the product down with it."""
    try:
        return check(request, view)
    except RedisError:
        logger.warning('rate limits are off: the cache is unreachable')
        return True


class PrincipalThrottle(SimpleRateThrottle):
    scope = 'principal'

    def allow_request(self, request, view):
        self.scope = 'principal' if request.user and request.user.is_authenticated else 'anon'
        self.rate = self.get_rate()
        self.num_requests, self.duration = self.parse_rate(self.rate)
        return open_when_down(super().allow_request, request, view)

    def get_cache_key(self, request, view):
        known = request.user and request.user.is_authenticated
        return self.cache_format % {'scope': self.scope, 'ident': request.user.pk if known else self.get_ident(request)}


class WriteScopedThrottle(ScopedRateThrottle):
    """
    Limits for expensive actions. ``throttle_scope`` applies to unsafe methods only, so listing does not use up the
    budget for creating. The check runs under a per-caller lock: DRF reads and writes its counter in two steps, and a
    burst of parallel requests would otherwise all pass.
    """

    def allow_request(self, request, view):
        if request.method in ('GET', 'HEAD', 'OPTIONS'):
            return True
        who = request.user.pk if request.user and request.user.is_authenticated else self.get_ident(request)
        with transaction.atomic(), connection.cursor() as c:
            c.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [f"throttle:{getattr(view, 'throttle_scope', '')}:{who}"])
            return open_when_down(super().allow_request, request, view)
