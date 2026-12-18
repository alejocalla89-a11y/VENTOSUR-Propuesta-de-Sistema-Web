"""
Configuración para desarrollo local.
Respeta variables de entorno si se usa Docker (PostgreSQL/Redis).
"""

import os

from .base import *  # noqa: F401,F403

# Desarrollo: debug activado
DEBUG = True

# Hosts permitidos para desarrollo
ALLOWED_HOSTS = [h.strip() for h in os.environ.get('ALLOWED_HOSTS', 'localhost,127.0.0.1,web').split(',') if h.strip()]

# Base de datos: SQLite por defecto, PostgreSQL si se configuró por entorno
if not os.environ.get('DB_ENGINE'):
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

# Cache: LocMem por defecto, Redis si se configuró por entorno
if not os.environ.get('CACHE_BACKEND'):
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'unique-snowflake-dev',
        }
    }

# Email en consola para desarrollo
if not os.environ.get('EMAIL_BACKEND'):
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'

# Desactivar HTTPS en desarrollo
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False

# Permitir iframe en desarrollo (para testing)
X_FRAME_OPTIONS = 'SAMEORIGIN'

# Logging más verboso en desarrollo
LOGGING['loggers']['django']['level'] = 'DEBUG'
LOGGING['loggers']['apps']['level'] = 'DEBUG'
LOGGING['handlers']['console']['level'] = 'DEBUG'

# Django Debug Toolbar (opcional - requiere django-debug-toolbar)
if os.environ.get('DEBUG_TOOLBAR', 'False').lower() in ('true', '1', 'yes'):
    INSTALLED_APPS += ['debug_toolbar']
    MIDDLEWARE = ['debug_toolbar.middleware.DebugToolbarMiddleware'] + MIDDLEWARE
    INTERNAL_IPS = ['127.0.0.1', 'localhost']
    DEBUG_TOOLBAR_CONFIG = {
        'SHOW_TOOLBAR_CALLBACK': lambda request: True,
    }

# Django Extensions (opcional - requiere django-extensions)
if os.environ.get('DJANGO_EXTENSIONS', 'False').lower() in ('true', '1', 'yes'):
    INSTALLED_APPS += ['django_extensions']

# Configuración para runserver_plus (django-extensions)
RUNSERVERPLUS_SERVER_ADDRESS_PORT = '0.0.0.0:8000'
