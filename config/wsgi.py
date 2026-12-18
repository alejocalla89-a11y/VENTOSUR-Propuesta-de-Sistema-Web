"""
WSGI config for VentoSur project.
"""

import os

from django.core.wsgi import get_wsgi_application

# Configurar settings module según entorno
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

application = get_wsgi_application()

# Para Gunicorn: application = application
# Para uWSGI: application = application
