"""
Configuración para ejecución de tests (CI/local).
Usa SQLite en memoria y hashers rápidos.
"""

from .base import *

DEBUG = False
SECRET_KEY = 'test-secret-key-not-for-production'
ALLOWED_HOSTS = ['localhost', '127.0.0.1', 'testserver']

# Base de datos en memoria (rápida y aislada)
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': ':memory:',
    }
}

# Cache local en memoria
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'unique-snowflake-testing',
    }
}

# Password hashing sin costo (acelera tests)
PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.MD5PasswordHasher',
]

# Email a memoria
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'

# Sin HTTPS en tests
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_HSTS_SECONDS = 0

# Logging mínimo durante tests
LOGGING = {
    'version': 1,
    'disable_existing_loggers': True,
    'handlers': {
        'null': {'class': 'logging.NullHandler'},
    },
    'root': {
        'handlers': ['null'],
        'level': 'CRITICAL',
    },
}

# Archivos estáticos: almacenamiento simple (sin manifest)
STATICFILES_STORAGE = 'django.contrib.staticfiles.storage.StaticFilesStorage'

# Desactivar middleware de logging pesado en tests
MIDDLEWARE = [m for m in MIDDLEWARE if m != 'config.middleware.RequestLoggingMiddleware']
