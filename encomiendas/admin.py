from django.contrib import admin

from auditoria.admin_mixins import AuditoriaAdminMixin

from .models import Encomienda


@admin.register(Encomienda)
class EncomiendaAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = (
        'codigo_guia',
        'remitente_nombre',
        'destinatario_nombre',
        'ruta',
        'peso_kg',
        'monto',
        'estado',
        'activo',
    )
    list_filter = ('estado', 'activo', 'ruta')
    search_fields = ('codigo_guia', 'remitente_nombre', 'remitente_dni', 'destinatario_nombre', 'destinatario_dni')
    readonly_fields = ('codigo_guia', 'fecha_registro', 'fecha_actualizacion')
    autocomplete_fields = ('ruta', 'salida', 'encargado')
    date_hierarchy = 'fecha_registro'
    list_per_page = 50
