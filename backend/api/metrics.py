"""Prometheus metrics. Alert on these; docs/OPERATIONS.md lists thresholds."""
from __future__ import annotations

import hmac
import time

from asgiref.sync import iscoroutinefunction, markcoroutinefunction
from django.conf import settings
from django.http import HttpResponse, HttpResponseForbidden
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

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
SCORING = Counter('interview_scoring_total', 'Scorecards produced', ['result'])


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
        HTTP.labels(request.method, match.route if match else 'unmatched', response.status_code).observe(time.perf_counter() - t0)


def metrics_view(request):
    """Bearer token when METRICS_TOKEN is set; otherwise only direct loopback callers."""
    if settings.METRICS_TOKEN:
        allowed = hmac.compare_digest(request.headers.get('Authorization', ''), f'Bearer {settings.METRICS_TOKEN}')
    else:
        allowed = request.META.get('REMOTE_ADDR') in ('127.0.0.1', '::1') and 'HTTP_X_FORWARDED_FOR' not in request.META
    return HttpResponse(generate_latest(), content_type=CONTENT_TYPE_LATEST) if allowed else HttpResponseForbidden()
