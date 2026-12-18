"""
Configuración para staging (pre-producción).
Similar a producción pero con debug info y datos de prueba.
"""

import os

from .production import *

# Staging: debug desactivado pero con más logs
DEBUG = False

# Permitir hosts de staging
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get('ALLOWED_HOSTS', 'staging.ventosur.com,localhost').split(',')
    if host.strip()
]

# Base de datos de staging (puede ser la misma que prod o separada)
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.environ.get('DB_NAME', 'ventosur_staging'),
        'USER': os.environ.get('DB_USER', 'ventosur'),
        'PASSWORD': os.environ.get('DB_PASSWORD'),
        'HOST': os.environ.get('DB_HOST', 'db'),
        'PORT': os.environ.get('DB_PORT', '5432'),
        'CONN_MAX_AGE': 60,
        'OPTIONS': {
            'connect_timeout': 10,
            'sslmode': 'prefer',
        },
    }
}

# Email a archivo o consola en staging
EMAIL_BACKEND = 'django.core.mail.backends.filebased.EmailBackend'
EMAIL_FILE_PATH = BASE_DIR / 'emails'

# Logging más verboso
LOGGING['loggers']['django']['level'] = 'DEBUG'
LOGGING['loggers']['apps']['level'] = 'DEBUG'

# Desactivar HSTS en staging (para permitir HTTP temporal)
SECURE_HSTS_SECONDS = 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False

# Cache más simple para staging
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.redis.RedisCache',
        'LOCATION': os.environ.get('REDIS_URL', 'redis://redis:6379/2'),
        'KEY_PREFIX': 'ventosur_staging',
    }
}
