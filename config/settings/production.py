"""
Configuración para producción.
¡REVISA CADA VALOR ANTES DE DESPLEGAR!
"""

import logging
import os

from .base import *

# =============================================================================
# SEGURIDAD CRÍTICA - OBLIGATORIO EN PRODUCCIÓN
# =============================================================================

# SECRET_KEY debe venir SIEMPRE de variable de entorno
SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY')
if not SECRET_KEY or SECRET_KEY == 'django-insecure-dev-only-change-in-production':
    raise ValueError(
        'DJANGO_SECRET_KEY debe configurarse en variables de entorno de producción. '
        'Genera una con: python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"'
    )

# DEBUG DESACTIVADO
DEBUG = False

# ALLOWED_HOSTS - CONFIGURAR CON TUS DOMINIOS REALES
ALLOWED_HOSTS = [host.strip() for host in os.environ.get('ALLOWED_HOSTS', '').split(',') if host.strip()]
if not ALLOWED_HOSTS:
    raise ValueError('ALLOWED_HOSTS debe configurarse con tus dominios (ej: ventosur.com,www.ventosur.com)')

# =============================================================================
# BASE DE DATOS - PostgreSQL RECOMENDADO
# =============================================================================
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.environ.get('DB_NAME', 'ventosur'),
        'USER': os.environ.get('DB_USER', 'ventosur'),
        'PASSWORD': os.environ.get('DB_PASSWORD'),
        'HOST': os.environ.get('DB_HOST', 'db'),  # 'db' para docker-compose
        'PORT': os.environ.get('DB_PORT', '5432'),
        'CONN_MAX_AGE': 60,
        'OPTIONS': {
            'connect_timeout': 10,
            'sslmode': 'require' if os.environ.get('DB_SSL', 'False').lower() in ('true', '1', 'yes') else 'prefer',
        },
    }
}

if not DATABASES['default']['PASSWORD']:
    raise ValueError('DB_PASSWORD debe configurarse en variables de entorno')

# =============================================================================
# SEGURIDAD HTTPS / COOKIES
# =============================================================================
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# Nginx termina TLS y reenvía la petición a Gunicorn por HTTP.
# Sin esto Django vería http:// y SECURE_SSL_REDIRECT causaría un bucle de
# redirecciones. Nginx envía X-Forwarded-Proto: https (ver proxy_params).
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# Orígenes de confianza para CSRF (separados por coma). Opcional: añade aquí
# otros dominios (por ejemplo el dominio sin www o un subdominio).
CSRF_TRUSTED_ORIGINS = [
    origen.strip() for origen in os.environ.get('CSRF_TRUSTED_ORIGINS', '').split(',') if origen.strip()
]

# HSTS (HTTP Strict Transport Security) - 1 año
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True

# Protección contra clickjacking
X_FRAME_OPTIONS = 'DENY'

# Content Security Policy (básica)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_BROWSER_XSS_FILTER = True
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'

# =============================================================================
# PAGOS ONLINE - validación estricta en producción
# =============================================================================
# En producción no se permite la pasarela simulada: usar 'mercadopago' con
# credenciales reales o 'ninguno' para vender solo con pago en taquilla.
_PAGOS_PROVIDER = os.environ.get('PAGOS_PROVIDER', 'ninguno').strip().lower()
if _PAGOS_PROVIDER not in ('mercadopago', 'ninguno'):
    raise ValueError(
        "PAGOS_PROVIDER en producción debe ser 'mercadopago' o 'ninguno' "
        "(el proveedor 'simulado' solo está permitido en desarrollo y tests)."
    )
if _PAGOS_PROVIDER == 'mercadopago':
    if not os.environ.get('MERCADOPAGO_ACCESS_TOKEN'):
        raise ValueError('MERCADOPAGO_ACCESS_TOKEN es obligatorio cuando PAGOS_PROVIDER=mercadopago.')
    if not os.environ.get('MERCADOPAGO_WEBHOOK_SECRET'):
        raise ValueError('MERCADOPAGO_WEBHOOK_SECRET es obligatorio cuando PAGOS_PROVIDER=mercadopago.')
PAGOS_PROVIDER = _PAGOS_PROVIDER

# =============================================================================
# CACHE - Redis (django-redis)
# =============================================================================
CACHES = {
    'default': {
        'BACKEND': 'django_redis.cache.RedisCache',
        'LOCATION': os.environ.get('REDIS_URL', 'redis://redis:6379/1'),
        'OPTIONS': {
            'CLIENT_CLASS': 'django_redis.client.DefaultClient',
            'IGNORE_EXCEPTIONS': True,
            'SOCKET_CONNECT_TIMEOUT': 5,
            'SOCKET_TIMEOUT': 5,
        },
        'KEY_PREFIX': 'ventosur',
        'TIMEOUT': 300,  # 5 minutos default
    }
}

# Sesiones en Redis
SESSION_ENGINE = 'django.contrib.sessions.backends.cache'
SESSION_CACHE_ALIAS = 'default'

# =============================================================================
# ARCHIVOS ESTÁTICOS Y MEDIA - WhiteNoise + Nginx
# =============================================================================
# WhiteNoise sirve archivos estáticos como respaldo si Nginx no los encuentra.
# Los archivos con hash (ManifestStaticFilesStorage) se cachean 1 año.
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'
WHITENOISE_USE_FINDERS = False
WHITENOISE_MAX_AGE = 31536000

# =============================================================================
# EMAIL - SMTP REAL (ej: SendGrid, Mailgun, AWS SES, Gmail SMTP)
# =============================================================================
# Configura SMTP solo si se definen las credenciales; si no, los correos se
# imprimen en consola (útil en instalaciones que aún no envían correo).
if os.environ.get('EMAIL_HOST_PASSWORD'):
    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
    EMAIL_HOST = os.environ.get('EMAIL_HOST', 'smtp.sendgrid.net')
    EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
    EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True').lower() in ('true', '1', 'yes')
    EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', 'apikey')
    EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD')
    DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', 'VentoSur <noreply@ventosur.com>')

# =============================================================================
# LOGGING - Estructurado para producción (JSON para ELK/Loki)
# =============================================================================
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'json': {
            '()': 'pythonjsonlogger.jsonlogger.JsonFormatter',
            'format': '%(levelname)s %(asctime)s %(module)s %(process)d %(thread)d %(message)s',
        },
        'verbose': {
            'format': '{levelname} {asctime} {module} {process:d} {thread:d} {message}',
            'style': '{',
        },
    },
    'filters': {
        'require_debug_false': {
            '()': 'django.utils.log.RequireDebugFalse',
        },
    },
    'handlers': {
        'console': {
            'level': 'INFO',
            'class': 'logging.StreamHandler',
            'formatter': 'json',
        },
        'file': {
            'level': 'INFO',
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': BASE_DIR / 'logs' / 'django.log',
            'maxBytes': 1024 * 1024 * 50,  # 50 MB
            'backupCount': 10,
            'formatter': 'json',
        },
        'error_file': {
            'level': 'ERROR',
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': BASE_DIR / 'logs' / 'errors.log',
            'maxBytes': 1024 * 1024 * 50,
            'backupCount': 10,
            'formatter': 'json',
        },
        'security_file': {
            'level': 'WARNING',
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': BASE_DIR / 'logs' / 'security.log',
            'maxBytes': 1024 * 1024 * 10,
            'backupCount': 5,
            'formatter': 'json',
        },
    },
    'root': {
        'handlers': ['console', 'file'],
        'level': 'INFO',
    },
    'loggers': {
        'django': {
            'handlers': ['console', 'file', 'error_file'],
            'level': 'INFO',
            'propagate': False,
        },
        'django.request': {
            'handlers': ['error_file'],
            'level': 'ERROR',
            'propagate': False,
        },
        'django.security': {
            'handlers': ['security_file', 'error_file'],
            'level': 'WARNING',
            'propagate': False,
        },
        'django.db.backends': {
            'handlers': ['console'],
            'level': 'WARNING',  # Cambiar a DEBUG para ver queries SQL
            'propagate': False,
        },
        'apps': {
            'handlers': ['console', 'file'],
            'level': 'INFO',
            'propagate': False,
        },
    },
}

# =============================================================================
# CORS (si usas API separada o frontend separado)
# =============================================================================
# CORS_ALLOWED_ORIGINS = os.environ.get('CORS_ALLOWED_ORIGINS', '').split(',')
# CORS_ALLOW_CREDENTIALS = True

# =============================================================================
# MONITOREO - Sentry (opcional pero recomendado)
# =============================================================================
SENTRY_DSN = os.environ.get('SENTRY_DSN')
if SENTRY_DSN:
    import sentry_sdk
    from sentry_sdk.integrations.django import DjangoIntegration
    from sentry_sdk.integrations.logging import LoggingIntegration

    sentry_logging = LoggingIntegration(
        level=logging.INFO,
        event_level=logging.ERROR,
    )
    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[DjangoIntegration(), sentry_logging],
        traces_sample_rate=0.1,
        profiles_sample_rate=0.1,
        environment='production',
    )

# =============================================================================
# CONFIGURACIONES ADICIONALES DE PRODUCCIÓN
# =============================================================================

# Configuración de archivos subidos
FILE_UPLOAD_PERMISSIONS = 0o644
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o755
