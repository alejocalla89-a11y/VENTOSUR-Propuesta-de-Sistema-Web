"""
Decoradores de autorización por rol para las vistas de VentoSur.
"""

from functools import wraps
from urllib.parse import urlparse

from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import redirect

ROLES_GESTION = ('ADMIN', 'JEFE')
ROLES_PASAJES = ('ADMIN', 'JEFE', 'BOLETERO')
ROLES_ENCOMIENDAS = ('ADMIN', 'JEFE', 'ENCOMIENDAS')
ROLES_OPERATIVOS = ('ADMIN', 'JEFE', 'BOLETERO', 'ENCOMIENDAS')


def tiene_rol(user, roles):
    """Devuelve True si el usuario está autenticado y es superusuario o tiene uno de ``roles``."""
    return bool(user.is_authenticated and (user.is_superuser or getattr(user, 'rol', None) in roles))


def rol_requerido(roles_permitidos):
    """
    Restringe el acceso a una vista según el rol del usuario.

    - Si no está autenticado: redirige al login conservando `next`.
    - Si es superusuario o su `rol` está en `roles_permitidos`: permite el acceso.
    - En caso contrario: muestra un mensaje de error y redirige al dashboard.
    """
    roles = set(roles_permitidos)

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path(), 'login')

            if tiene_rol(request.user, roles):
                return view_func(request, *args, **kwargs)

            messages.error(
                request,
                'No tienes permisos para acceder a esta sección.',
            )
            # Evitar open redirect: solo volver a 'dashboard' (ruta nombrada)
            return redirect('dashboard')

        return _wrapped_view

    return decorator


def es_jefe_o_admin(user):
    """Helper reutilizable: ¿tiene perfil de gestión?"""
    return tiene_rol(user, ROLES_GESTION)


def es_solo_lectura(request):
    """Helper para saber si el método HTTP es de solo lectura."""
    return request.method in ('GET', 'HEAD', 'OPTIONS')


def es_url_interna(url):
    """Verifica que una URL de redirección sea interna (previene open redirect)."""
    if not url:
        return False
    parsed = urlparse(url)
    return not parsed.netloc and not parsed.scheme
