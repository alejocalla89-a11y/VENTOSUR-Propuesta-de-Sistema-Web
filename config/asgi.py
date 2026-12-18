"""
ASGI config for VentoSur project.
Para WebSockets (Django Channels) en el futuro.
"""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

# Para Django Channels (cuando se implemente WebSockets):
# from channels.routing import ProtocolTypeRouter, URLRouter
# from channels.auth import AuthMiddlewareStack
# import apps.routing
#
# application = ProtocolTypeRouter({
#     "http": get_asgi_application(),
#     "websocket": AuthMiddlewareStack(URLRouter(apps.routing.websocket_urlpatterns)),
# })

application = get_asgi_application()
