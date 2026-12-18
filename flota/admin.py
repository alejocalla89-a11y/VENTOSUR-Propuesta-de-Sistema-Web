from django.contrib import admin

from auditoria.admin_mixins import AuditoriaAdminMixin

from .models import Agencia, Asiento, Bus, Conductor, Ruta, Salida


@admin.register(Agencia)
class AgenciaAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = ('nombre', 'ciudad', 'telefono', 'activo')
    list_filter = ('activo', 'ciudad')
    search_fields = ('nombre', 'ciudad', 'direccion')
    list_editable = ('activo',)


@admin.register(Ruta)
class RutaAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = ('origen', 'destino', 'precio_pasaje', 'duracion_horas', 'activo')
    list_filter = ('activo', 'origen', 'destino')
    search_fields = ('origen__nombre', 'destino__nombre', 'origen__ciudad', 'destino__ciudad')
    list_editable = ('precio_pasaje', 'activo')


@admin.register(Bus)
class BusAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = ('placa', 'modelo', 'filas', 'columnas', 'total_asientos', 'activo')
    list_filter = ('activo',)
    search_fields = ('placa', 'modelo')
    list_editable = ('activo',)


@admin.register(Asiento)
class AsientoAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = ('bus', 'numero', 'fila', 'columna')
    list_filter = ('bus',)
    search_fields = ('bus__placa',)


@admin.register(Conductor)
class ConductorAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = ('dni', 'nombres', 'licencia', 'telefono', 'activo')
    list_filter = ('activo',)
    search_fields = ('dni', 'nombres', 'licencia')
    list_editable = ('activo',)


@admin.register(Salida)
class SalidaAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = ('ruta', 'bus', 'conductor', 'fecha_hora_salida', 'estado', 'activo')
    list_filter = ('estado', 'activo', 'ruta')
    search_fields = ('ruta__origen__ciudad', 'ruta__destino__ciudad', 'bus__placa', 'conductor__nombres')
    date_hierarchy = 'fecha_hora_salida'
    autocomplete_fields = ('ruta', 'bus', 'conductor')
    list_editable = ('estado', 'activo')
