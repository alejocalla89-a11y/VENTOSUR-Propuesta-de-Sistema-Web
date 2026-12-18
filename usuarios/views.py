"""
Vistas para la app Usuarios (gestión de cuentas y perfil).
"""

from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from auditoria.models import AuditLog
from auditoria.services import calcular_cambios, registrar_auditoria, resumen_cambios, snapshot
from flota.models import Agencia
from usuarios.decorators import rol_requerido

from .forms import (
    CambiarPasswordForm,
    PerfilForm,
    UsuarioCreateForm,
    UsuarioEditForm,
)

Usuario = get_user_model()

CAMPOS_AUDITORIA_USUARIO = ('username', 'first_name', 'last_name', 'email', 'dni', 'rol', 'agencia', 'is_active')
CAMPOS_AUDITORIA_PERFIL = ('first_name', 'last_name', 'email', 'dni')


def _puede_gestionar(request_user):
    """Indica si el usuario puede gestionar otras cuentas."""
    return request_user.is_superuser or request_user.rol in ('ADMIN', 'JEFE')


def _queryset_gestionable(request_user):
    """Queryset de usuarios que el usuario actual puede ver/editar."""
    qs = Usuario.objects.select_related('agencia').all()
    if request_user.is_superuser or request_user.rol == 'ADMIN':
        return qs
    # Un jefe solo gestiona usuarios de su propia agencia (no admins)
    if request_user.rol == 'JEFE':
        return qs.filter(agencia=request_user.agencia).exclude(rol='ADMIN')
    return qs.none()


@rol_requerido(['ADMIN', 'JEFE'])
def lista_usuarios(request):
    """Lista de usuarios con búsqueda y filtros."""
    q = request.GET.get('q', '').strip()
    rol = request.GET.get('rol', '')
    agencia_id = request.GET.get('agencia', '')
    activo = request.GET.get('activo', '')

    usuarios = _queryset_gestionable(request.user)

    if q:
        usuarios = usuarios.filter(
            Q(username__icontains=q)
            | Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
            | Q(email__icontains=q)
            | Q(dni__icontains=q)
        )
    if rol:
        usuarios = usuarios.filter(rol=rol)
    if agencia_id:
        usuarios = usuarios.filter(agencia_id=agencia_id)
    if activo in ('true', 'false'):
        usuarios = usuarios.filter(is_active=(activo == 'true'))

    usuarios = usuarios.order_by('username')

    paginator = Paginator(usuarios, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(
        request,
        'usuarios/lista.html',
        {
            'page_obj': page_obj,
            'query': q,
            'rol': rol,
            'agencia_id': agencia_id,
            'activo': activo,
            'roles': Usuario.ROLES,
            'agencias': Agencia.objects.filter(activo=True).order_by('ciudad', 'nombre'),
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def crear_usuario(request):
    """Crear un nuevo usuario."""
    if request.method == 'POST':
        form = UsuarioCreateForm(request.POST, request_user=request.user)
        if form.is_valid():
            user = form.save()
            registrar_auditoria(
                request,
                accion=AuditLog.ACCION_CREAR,
                entidad='Usuario',
                entidad_id=user.pk,
                descripcion=f'Usuario "{user.username}" creado con rol {user.get_rol_display()}',
                datos={'rol': user.rol, 'agencia_id': user.agencia_id, 'is_active': user.is_active},
            )
            messages.success(request, f'Usuario "{user.username}" creado correctamente.')
            return redirect('usuarios:lista_usuarios')
    else:
        form = UsuarioCreateForm(request_user=request.user)

    return render(
        request,
        'usuarios/form.html',
        {
            'form': form,
            'titulo': 'Nuevo Usuario',
            'accion': 'Crear Usuario',
            'es_creacion': True,
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def editar_usuario(request, usuario_id):
    """Editar un usuario existente."""
    usuario = get_object_or_404(_queryset_gestionable(request.user), id=usuario_id)
    antes = snapshot(usuario, CAMPOS_AUDITORIA_USUARIO)

    if request.method == 'POST':
        form = UsuarioEditForm(request.POST, instance=usuario, request_user=request.user)
        if form.is_valid():
            form.save()
            cambios = calcular_cambios(antes, snapshot(usuario, CAMPOS_AUDITORIA_USUARIO))
            if cambios:
                registrar_auditoria(
                    request,
                    accion=AuditLog.ACCION_EDITAR,
                    entidad='Usuario',
                    entidad_id=usuario.pk,
                    descripcion=f'Usuario "{usuario.username}" actualizado ({resumen_cambios(cambios)})',
                    datos={'cambios': cambios},
                )
            messages.success(request, f'Usuario "{usuario.username}" actualizado correctamente.')
            return redirect('usuarios:lista_usuarios')
    else:
        form = UsuarioEditForm(instance=usuario, request_user=request.user)

    return render(
        request,
        'usuarios/form.html',
        {
            'form': form,
            'usuario': usuario,
            'titulo': f'Editar: {usuario.username}',
            'accion': 'Guardar Cambios',
            'es_creacion': False,
        },
    )


@rol_requerido(['ADMIN'])
def eliminar_usuario(request, usuario_id):
    """Eliminar un usuario (solo ADMIN). Bloquea si tiene actividad registrada."""
    usuario = get_object_or_404(Usuario, id=usuario_id)

    if usuario == request.user:
        messages.error(request, 'No puedes eliminar tu propia cuenta.')
        return redirect('usuarios:lista_usuarios')

    if usuario.is_superuser:
        messages.error(request, 'No se puede eliminar a un superusuario.')
        return redirect('usuarios:lista_usuarios')

    dependencias = []
    if usuario.pasajes_vendidos.exists():
        dependencias.append(f'{usuario.pasajes_vendidos.count()} pasajes')
    if usuario.encomiendas_registradas.exists():
        dependencias.append(f'{usuario.encomiendas_registradas.count()} encomiendas')
    if usuario.cierres_caja.exists():
        dependencias.append(f'{usuario.cierres_caja.count()} cierres de caja')

    if request.method == 'POST':
        usuario_id = usuario.pk
        if dependencias:
            # En lugar de borrar, desactivar (preserva integridad referencial)
            usuario.is_active = False
            usuario.save(update_fields=['is_active'])
            registrar_auditoria(
                request,
                accion=AuditLog.ACCION_DESACTIVAR,
                entidad='Usuario',
                entidad_id=usuario_id,
                descripcion=(
                    f'Usuario "{usuario.username}" desactivado en lugar de eliminado '
                    f'(tiene {", ".join(dependencias)})'
                ),
                datos={'dependencias': dependencias, 'motivo': 'dependencias'},
            )
            messages.warning(
                request,
                f'El usuario "{usuario.username}" tiene {", ".join(dependencias)}; '
                'en lugar de eliminarlo se desactivó para preservar el historial.',
            )
        else:
            username = usuario.username
            usuario.delete()
            registrar_auditoria(
                request,
                accion=AuditLog.ACCION_ELIMINAR,
                entidad='Usuario',
                entidad_id=usuario_id,
                descripcion=f'Usuario "{username}" eliminado',
                datos={'username': username},
            )
            messages.success(request, f'Usuario "{username}" eliminado.')
        return redirect('usuarios:lista_usuarios')

    return render(
        request,
        'usuarios/confirmar_eliminar.html',
        {
            'usuario': usuario,
            'dependencias': dependencias,
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def toggle_usuario(request, usuario_id):
    """Activar/Desactivar usuario vía AJAX."""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Método no permitido'}, status=405)

    usuario = get_object_or_404(_queryset_gestionable(request.user), id=usuario_id)

    if usuario == request.user:
        return JsonResponse({'success': False, 'error': 'No puedes desactivar tu propia cuenta.'}, status=400)
    if usuario.is_superuser:
        return JsonResponse({'success': False, 'error': 'No se puede desactivar a un superusuario.'}, status=400)

    usuario.is_active = not usuario.is_active
    usuario.save(update_fields=['is_active'])
    registrar_auditoria(
        request,
        accion=AuditLog.ACCION_ACTIVAR if usuario.is_active else AuditLog.ACCION_DESACTIVAR,
        entidad='Usuario',
        entidad_id=usuario.pk,
        descripcion=f'Usuario "{usuario.username}" {"activado" if usuario.is_active else "desactivado"}',
        datos={'activo': usuario.is_active},
    )

    return JsonResponse(
        {
            'success': True,
            'activo': usuario.is_active,
            'mensaje': f'Usuario {"activado" if usuario.is_active else "desactivado"}.',
        }
    )


@login_required
def perfil(request):
    """Perfil del usuario autenticado (ver/editar datos propios)."""
    if request.method == 'POST':
        antes = snapshot(request.user, CAMPOS_AUDITORIA_PERFIL)
        form = PerfilForm(request.POST, instance=request.user)
        if form.is_valid():
            form.save()
            cambios = calcular_cambios(antes, snapshot(request.user, CAMPOS_AUDITORIA_PERFIL))
            if cambios:
                registrar_auditoria(
                    request,
                    accion=AuditLog.ACCION_EDITAR,
                    entidad='Usuario',
                    entidad_id=request.user.pk,
                    descripcion=f'Perfil de "{request.user.username}" actualizado ({resumen_cambios(cambios)})',
                    datos={'cambios': cambios, 'propio': True},
                )
            messages.success(request, 'Perfil actualizado correctamente.')
            return redirect('usuarios:perfil')
    else:
        form = PerfilForm(instance=request.user)

    return render(request, 'usuarios/perfil.html', {'form': form})


@login_required
def cambiar_password(request):
    """Cambio de contraseña del usuario autenticado."""
    if request.method == 'POST':
        form = CambiarPasswordForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)  # Evita cerrar sesión
            registrar_auditoria(
                request,
                accion=AuditLog.ACCION_CAMBIO_PASSWORD,
                entidad='Usuario',
                entidad_id=user.pk,
                descripcion=f'Contraseña actualizada por "{user.username}"',
            )
            messages.success(request, 'Contraseña actualizada correctamente.')
            return redirect('usuarios:perfil')
    else:
        form = CambiarPasswordForm(request.user)

    return render(request, 'usuarios/password.html', {'form': form})
