"""
Mixin para registrar en la auditoría las operaciones hechas desde Django Admin.

Se aplica a los ModelAdmin de negocio y de usuarios para que los cambios de
precios, flota, pasajes, encomiendas o cuentas también queden trazados cuando
se realizan desde el panel de administración.
"""

from django.core.exceptions import FieldDoesNotExist

from .models import AuditLog
from .services import CAMPOS_PRECIO_RUTA, etiqueta_entidad, registrar_auditoria, serializar_valor

CAMPOS_SENSIBLES = {'password'}


class AuditoriaAdminMixin:
    """Registra altas, ediciones y bajas realizadas desde el admin."""

    def _cambios_form(self, obj, form):
        cambios = {}
        for nombre in form.changed_data:
            try:
                field = obj._meta.get_field(nombre)
            except FieldDoesNotExist:
                continue
            if nombre in CAMPOS_SENSIBLES:
                antes = despues = '***'
            else:
                antes = serializar_valor(form.initial.get(nombre))
                despues = serializar_valor(getattr(obj, field.attname, None))
            if antes != despues:
                cambios[nombre] = {'antes': antes, 'despues': despues}
        return cambios

    def save_model(self, request, obj, form, change):
        cambios = self._cambios_form(obj, form) if change else {}
        super().save_model(request, obj, form, change)

        entidad = etiqueta_entidad(obj)
        objeto_id = obj.pk
        objeto_texto = str(obj)

        if not change:
            registrar_auditoria(
                request,
                accion=AuditLog.ACCION_CREAR,
                entidad=entidad,
                entidad_id=objeto_id,
                descripcion=f'{entidad} "{objeto_texto}" creado desde administración',
                datos={'admin': True, 'objeto': objeto_texto},
            )
            return

        if not cambios:
            return

        registrar_auditoria(
            request,
            accion=AuditLog.ACCION_EDITAR,
            entidad=entidad,
            entidad_id=objeto_id,
            descripcion=f'{entidad} "{objeto_texto}" actualizado desde administración ({", ".join(cambios)})',
            datos={'admin': True, 'objeto': objeto_texto, 'cambios': cambios},
        )

        if obj._meta.label == 'flota.Ruta':
            cambios_precio = {campo: valor for campo, valor in cambios.items() if campo in CAMPOS_PRECIO_RUTA}
            if cambios_precio:
                registrar_auditoria(
                    request,
                    accion=AuditLog.ACCION_CAMBIO_PRECIO,
                    entidad='Ruta',
                    entidad_id=objeto_id,
                    descripcion=f'Precios de la ruta "{objeto_texto}" actualizados desde administración',
                    datos={'admin': True, 'ruta': objeto_texto, 'cambios': cambios_precio},
                )

    def delete_model(self, request, obj):
        entidad = etiqueta_entidad(obj)
        objeto_id = obj.pk
        objeto_texto = str(obj)
        super().delete_model(request, obj)
        registrar_auditoria(
            request,
            accion=AuditLog.ACCION_ELIMINAR,
            entidad=entidad,
            entidad_id=objeto_id,
            descripcion=f'{entidad} "{objeto_texto}" eliminado desde administración',
            datos={'admin': True, 'objeto': objeto_texto},
        )

    def delete_queryset(self, request, queryset):
        entidad = etiqueta_entidad(queryset.model)
        eliminados = [(obj.pk, str(obj)) for obj in queryset]
        super().delete_queryset(request, queryset)
        for objeto_id, objeto_texto in eliminados:
            registrar_auditoria(
                request,
                accion=AuditLog.ACCION_ELIMINAR,
                entidad=entidad,
                entidad_id=objeto_id,
                descripcion=f'{entidad} "{objeto_texto}" eliminado desde administración (eliminación masiva)',
                datos={'admin': True, 'objeto': objeto_texto, 'masivo': True},
            )
