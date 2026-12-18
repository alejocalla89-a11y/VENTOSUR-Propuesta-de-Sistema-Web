"""
Señales de autenticación que alimentan la auditoría persistente.

Se conectan al cargar la app (``AuditoriaConfig.ready``). El logging a
archivo/consola de estos mismos eventos sigue viviendo en
``config.middleware``.
"""

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from .models import AuditLog
from .services import registrar_auditoria


@receiver(user_logged_in)
def auditar_login(sender, request, user, **kwargs):
    if user is None:
        return
    registrar_auditoria(
        request,
        usuario=user,
        accion=AuditLog.ACCION_LOGIN,
        entidad='Sesión',
        entidad_id=user.pk,
        descripcion=f'Inicio de sesión de "{user.username}"',
        datos={'rol': getattr(user, 'rol', '')},
    )


@receiver(user_logged_out)
def auditar_logout(sender, request, user, **kwargs):
    if user is None:
        return
    registrar_auditoria(
        request,
        usuario=user,
        accion=AuditLog.ACCION_LOGOUT,
        entidad='Sesión',
        entidad_id=user.pk,
        descripcion=f'Cierre de sesión de "{user.username}"',
    )


@receiver(user_login_failed)
def auditar_login_fallido(sender, credentials, request, **kwargs):
    username = credentials.get('username') or credentials.get('remote_user') or 'desconocido'
    registrar_auditoria(
        request,
        accion=AuditLog.ACCION_LOGIN_FALLIDO,
        entidad='Sesión',
        descripcion=f'Intento fallido de inicio de sesión para "{username}"',
        datos={'username': username},
        usuario_username=username,
    )
