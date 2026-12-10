"""ASGI config — HTTP plus tenant-scoped WebSocket order events (PRD section 17)."""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

application = get_asgi_application()

# WebSocket support (PRD section 17). The HTTP application above is reused as
# the `http` branch; only the `websocket` branch is new.
from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402

from config.routing import websocket_urlpatterns  # noqa: E402

application = ProtocolTypeRouter({
    'http': application,
    'websocket': AuthMiddlewareStack(URLRouter(websocket_urlpatterns)),
})
