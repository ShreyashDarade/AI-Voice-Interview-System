"""
ASGI entry point: HTTP and WebSocket.

WebSockets pass an Origin check (cross-site WebSocket hijacking) on top of the signed candidate token each one presents.
"""
import os
import threading

from channels.routing import ProtocolTypeRouter, URLRouter
from channels.security.websocket import OriginValidator
from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django_app = get_asgi_application()          # initialise Django before importing anything that touches models

from django.conf import settings  # noqa: E402

from api.routing import websocket_urlpatterns  # noqa: E402
from interview import voice_warm_up  # noqa: E402
from proctoring import session_runtime  # noqa: E402

allowed_origins = [*settings.CORS_ALLOWED_ORIGINS, *(f'https://{h}' for h in settings.ALLOWED_HOSTS)]


async def http(scope, receive, send):
    """Probes and scrapers address a replica by IP, which ALLOWED_HOSTS would refuse."""
    if scope['path'] == '/metrics' or scope['path'].startswith('/api/health/'):
        headers = [(k, v) for k, v in scope['headers'] if k != b'host']
        scope = {**scope, 'headers': [*headers, (b'host', settings.ALLOWED_HOSTS[0].encode())]}
    await django_app(scope, receive, send)


application = ProtocolTypeRouter({
    'http': http,
    'websocket': OriginValidator(URLRouter(websocket_urlpatterns), allowed_origins),
})

# Readiness stays negative until this finishes.
threading.Thread(target=lambda: (voice_warm_up.warm_up(), session_runtime.warm_up()), name='warm-up', daemon=True).start()
