"""
Context processors globales para templates.
"""

from django.conf import settings
from django.utils import timezone

from pagos.providers import nombre_proveedor_configurado, pagos_online_disponibles
from usuarios.decorators import ROLES_ENCOMIENDAS, ROLES_GESTION, ROLES_PASAJES, tiene_rol


def app_info(request):
    """
    Información global de la aplicación disponible en todos los templates.
    """
    user = request.user
    return {
        'APP_NAME': 'VentoSur',
        'APP_VERSION': getattr(settings, 'APP_VERSION', '1.0.0'),
        'APP_ENVIRONMENT': getattr(settings, 'DJANGO_ENV', 'development'),
        'CURRENT_YEAR': timezone.now().year,
        'DEBUG': settings.DEBUG,
        'USER_ROL': getattr(user, 'rol', None) if user.is_authenticated else None,
        'USER_AGENCIA': getattr(user, 'agencia', None) if user.is_authenticated else None,
        'PUEDE_PASAJES': tiene_rol(user, ROLES_PASAJES),
        'PUEDE_ENCOMIENDAS': tiene_rol(user, ROLES_ENCOMIENDAS),
        'PUEDE_GESTION': tiene_rol(user, ROLES_GESTION),
        'ES_ADMIN': tiene_rol(user, ('ADMIN',)),
        'PAGOS_ONLINE_DISPONIBLES': pagos_online_disponibles(),
        'PAGOS_PROVIDER': nombre_proveedor_configurado(),
    }


def analytics(request):
    """
    IDs de analytics/tracking (Google Analytics, Matomo, etc.)
    Configurar via environment variables.
    """
    return {
        'GA_MEASUREMENT_ID': getattr(settings, 'GA_MEASUREMENT_ID', ''),
        'MATOMO_SITE_ID': getattr(settings, 'MATOMO_SITE_ID', ''),
        'MATOMO_URL': getattr(settings, 'MATOMO_URL', ''),
    }
