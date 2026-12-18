"""
Protección antiabuso para la venta online (límite de intentos por IP).

Nginx aplica además su propio rate limiting en producción; este límite en
Django protege incluso si la app se expone sin proxy o con otro proxy.
"""

from django.conf import settings
from django.core.cache import cache

from auditoria.services import obtener_ip

TIMEOUT_SEGUNDOS = 3600


def ip_cliente(request):
    """IP normalizada del cliente (X-Real-IP / X-Forwarded-For / REMOTE_ADDR)."""
    return obtener_ip(request) or 'desconocida'


def reserva_bloqueada(request):
    """
    Registra un intento de reserva y devuelve True si la IP superó el límite.

    Si el límite es 0 o el cache falla, no bloquea (la disponibilidad del
    asiento y la restricción única de BD siguen siendo la barrera real).
    """
    limite = getattr(settings, 'VENTA_ONLINE_MAX_RESERVAS_POR_HORA', 10)
    if limite <= 0:
        return False

    clave = f'venta_online:reservas:{ip_cliente(request)}'
    try:
        if cache.add(clave, 1, timeout=TIMEOUT_SEGUNDOS):
            return False
        intentos = cache.incr(clave)
        return intentos > limite
    except Exception:
        # Si el backend de cache no está disponible no se bloquea la venta.
        return False
