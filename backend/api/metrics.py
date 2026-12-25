"""Prometheus metrics. Alert on these; docs/OPERATIONS.md lists thresholds."""
from __future__ import annotations

import hmac
import time

from asgiref.sync import iscoroutinefunction, markcoroutinefunction
from django.conf import settings
from django.http import HttpResponse, HttpResponseForbidden
from django.db import DatabaseError, connection
from prometheus_client import CONTENT_TYPE_LATEST, REGISTRY, Counter, Gauge, Histogram, generate_latest
from prometheus_client.core import GaugeMetricFamily

HTTP = Histogram('http_request_seconds', 'HTTP latency', ['method', 'route', 'status'],
                 buckets=(.01, .025, .05, .1, .25, .5, 1, 2.5, 5, 10, 30))
SOCKETS = Gauge('interview_sockets', 'Open candidate sockets in this process')
SOCKETS_REFUSED = Counter('interview_sockets_refused_total', 'Sockets refused because the process is full')
FRAMES = Counter('proctor_frames_total', 'Webcam frames', ['result'])
FRAME_SECONDS = Histogram('proctor_frame_seconds', 'Frame analysis time including queueing',
                          buckets=(.01, .025, .05, .1, .2, .4, .8, 1.6))
SIGNALS = Counter('proctor_signals_total', 'Signals that counted towards risk', ['kind'])
VOICE_CONNECTS = Counter('voice_model_connects_total', 'Connections to the voice model', ['result'])
VOICE_FIRST_AUDIO = Histogram('voice_response_seconds', 'End of candidate speech to first interviewer audio',
                              buckets=(.25, .5, .75, 1, 1.5, 2, 3, 5, 10))


class WorkCollector:
    """What the workers did, read from the database when Prometheus asks. Workers serve no HTTP, so counters inside them would never be seen.
    Every replica reports the same numbers: use ``max`` in alerts."""

    def describe(self):
        return []                                    # so that registering does not touch the database

    def collect(self):
        up = GaugeMetricFamily('database_up', 'The database answers this process')
        late = GaugeMetricFamily('jobs_late', 'Jobs that should have started more than 5 minutes ago')
        failed = GaugeMetricFamily('jobs_failed_last_hour', 'Jobs that gave up in the last hour', labels=['task'])
        cards = GaugeMetricFamily('scorecards_last_hour', 'Scorecards by outcome in the last hour', labels=['status'])
        waiting = GaugeMetricFamily('scorecard_oldest_pending_seconds', 'Age of the oldest scorecard that is still being made')
        try:
            with connection.cursor() as c:
                # a job meant to start at once has no scheduled_at: it waits since it was deferred
                c.execute("SELECT count(*) FROM procrastinate_jobs j WHERE j.status = 'todo' AND coalesce(j.scheduled_at, "
                          "(SELECT max(e.at) FROM procrastinate_events e WHERE e.job_id = j.id)) < now() - interval '5 minutes'")
                late.add_metric([], c.fetchone()[0])
                c.execute("SELECT j.task_name, count(DISTINCT j.id) FROM procrastinate_events e JOIN procrastinate_jobs j ON j.id = e.job_id "
                          "WHERE e.type = 'failed' AND e.at > now() - interval '1 hour' GROUP BY 1")
                for task, n in c.fetchall():
                    failed.add_metric([task], n)
                c.execute("SELECT status, count(*) FROM core_scorecard WHERE updated_at > now() - interval '1 hour' GROUP BY 1")
                for status, n in c.fetchall():
                    cards.add_metric([status], n)
                # updated_at of a pending card is when scoring was asked for
                c.execute("SELECT coalesce(extract(epoch FROM now() - min(updated_at)), 0) FROM core_scorecard WHERE status = 'pending'")
                waiting.add_metric([], float(c.fetchone()[0]))
            up.add_metric([], 1)
        except DatabaseError:
            up.add_metric([], 0)
        return [up, late, failed, cards, waiting]


REGISTRY.register(WorkCollector())


METHODS = {'GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'}


class MetricsMiddleware:
    sync_capable = async_capable = True

    def __init__(self, get_response):
        self.get_response = get_response
        if iscoroutinefunction(get_response):
            markcoroutinefunction(self)

    def __call__(self, request):
        if iscoroutinefunction(self):
            return self._async(request)
        t0 = time.perf_counter()
        response = self.get_response(request)
        self._observe(request, response, t0)
        return response

    async def _async(self, request):
        t0 = time.perf_counter()
        response = await self.get_response(request)
        self._observe(request, response, t0)
        return response

    @staticmethod
    def _observe(request, response, t0):
        match = getattr(request, 'resolver_match', None)
        # one time series per label: a caller must not be able to invent new ones
        HTTP.labels(request.method if request.method in METHODS else 'other', match.route if match else 'unmatched', response.status_code).observe(time.perf_counter() - t0)


def metrics_view(request):
    """Bearer token when METRICS_TOKEN is set; otherwise only direct loopback callers."""
    if settings.METRICS_TOKEN:
        allowed = hmac.compare_digest(request.headers.get('Authorization', ''), f'Bearer {settings.METRICS_TOKEN}')
    else:
        allowed = request.META.get('REMOTE_ADDR') in ('127.0.0.1', '::1') and 'HTTP_X_FORWARDED_FOR' not in request.META
    return HttpResponse(generate_latest(), content_type=CONTENT_TYPE_LATEST) if allowed else HttpResponseForbidden()
