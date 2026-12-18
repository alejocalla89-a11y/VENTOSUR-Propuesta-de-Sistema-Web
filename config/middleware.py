"""
Middleware personalizado para VentoSur.
"""

import logging
import time
import uuid

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver
from django.utils.deprecation import MiddlewareMixin

logger = logging.getLogger('apps.requests')
security_logger = logging.getLogger('django.security')


class RequestLoggingMiddleware(MiddlewareMixin):
    """
    Middleware para logging de requests con correlation ID.
    Útil para tracing distribuido y debugging.
    """

    def process_request(self, request):
        # Generar o usar correlation ID existente
        correlation_id = request.headers.get('X-Correlation-ID') or str(uuid.uuid4())[:8]
        request.correlation_id = correlation_id
        request.start_time = time.time()

        # Log request entrante
        logger.info(
            'Request iniciado',
            extra={
                'correlation_id': correlation_id,
                'method': request.method,
                'path': request.path,
                'user': getattr(request.user, 'username', 'anonymous') if hasattr(request, 'user') else 'anonymous',
                'ip': self._get_client_ip(request),
                'user_agent': request.META.get('HTTP_USER_AGENT', '')[:200],
            },
        )
        return None

    def process_response(self, request, response):
        # Calcular duración
        duration = time.time() - getattr(request, 'start_time', time.time())
        correlation_id = getattr(request, 'correlation_id', 'unknown')

        # Agregar headers de respuesta
        response['X-Correlation-ID'] = correlation_id
        response['X-Response-Time'] = f'{duration:.3f}s'

        # Log response
        log_level = logging.WARNING if response.status_code >= 400 else logging.INFO
        logger.log(
            log_level,
            'Request completado',
            extra={
                'correlation_id': correlation_id,
                'method': request.method,
                'path': request.path,
                'status_code': response.status_code,
                'duration_ms': round(duration * 1000, 2),
                'user': getattr(request.user, 'username', 'anonymous') if hasattr(request, 'user') else 'anonymous',
            },
        )

        # Log de seguridad para errores 4xx/5xx
        if response.status_code >= 400:
            security_logger.warning(
                f'HTTP {response.status_code} - {request.method} {request.path}',
                extra={
                    'correlation_id': correlation_id,
                    'status_code': response.status_code,
                    'ip': self._get_client_ip(request),
                    'user': getattr(request.user, 'username', 'anonymous') if hasattr(request, 'user') else 'anonymous',
                },
            )

        return response

    def _get_client_ip(self, request):
        """Obtener IP real del cliente (considerando proxies)."""
        x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
        if x_forwarded_for:
            return x_forwarded_for.split(',')[0].strip()
        return request.META.get('REMOTE_ADDR', 'unknown')


class SecurityHeadersMiddleware(MiddlewareMixin):
    """
    Headers de seguridad adicionales.
    """

    def process_response(self, request, response):
        # Prevenir MIME sniffing
        response['X-Content-Type-Options'] = 'nosniff'

        # Prevenir clickjacking
        response['X-Frame-Options'] = 'DENY'

        # XSS protection (legacy pero útil)
        response['X-XSS-Protection'] = '1; mode=block'

        # Referrer policy
        response['Referrer-Policy'] = 'strict-origin-when-cross-origin'

        # Permissions policy (feature policy)
        response['Permissions-Policy'] = (
            'geolocation=(), microphone=(), camera=(), ' 'payment=(), usb=(), magnetometer=(), gyroscope=()'
        )

        return response


# Signals para auditoría de autenticación
@receiver(user_logged_in)
def log_user_login(sender, request, user, **kwargs):
    logger.info(
        'Usuario autenticado',
        extra={
            'user_id': user.id,
            'username': user.username,
            'ip': get_client_ip(request),
            'user_agent': request.META.get('HTTP_USER_AGENT', '')[:200],
        },
    )


@receiver(user_logged_out)
def log_user_logout(sender, request, user, **kwargs):
    if user:
        logger.info(
            'Usuario cerró sesión',
            extra={
                'user_id': user.id,
                'username': user.username,
                'ip': get_client_ip(request),
            },
        )


@receiver(user_login_failed)
def log_user_login_failed(sender, credentials, request, **kwargs):
    security_logger.warning(
        'Intento de login fallido',
        extra={
            'username': credentials.get('username', 'unknown'),
            'ip': get_client_ip(request),
            'user_agent': request.META.get('HTTP_USER_AGENT', '')[:200],
        },
    )


def get_client_ip(request):
    """Helper para obtener IP del cliente."""
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        return x_forwarded_for.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR', 'unknown')
