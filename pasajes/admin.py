from django.contrib import admin

from auditoria.admin_mixins import AuditoriaAdminMixin

from .models import Pasaje


@admin.register(Pasaje)
class PasajeAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = (
        'id',
        'pasajero_nombre',
        'pasajero_dni',
        'salida',
        'asiento',
        'precio',
        'estado',
        'canal',
        'codigo',
        'fecha_abordaje',
        'abordado_por',
        'vendedor',
    )
    list_filter = ('estado', 'canal', 'salida__ruta', 'vendedor')
    search_fields = ('pasajero_nombre', 'pasajero_dni', 'pasajero_telefono', 'pasajero_email', 'codigo')
    readonly_fields = ('fecha_emision', 'fecha_abordaje', 'abordado_por')
    autocomplete_fields = ('salida', 'asiento', 'vendedor', 'pasaje_anterior')
    date_hierarchy = 'fecha_emision'
    list_per_page = 50
