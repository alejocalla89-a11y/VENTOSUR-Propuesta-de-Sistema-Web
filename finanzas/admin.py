from django.contrib import admin

from auditoria.admin_mixins import AuditoriaAdminMixin

from .models import Alerta, CierreCaja


@admin.register(CierreCaja)
class CierreCajaAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = (
        'fecha',
        'usuario',
        'agencia',
        'total_pasajes',
        'total_encomiendas',
        'total_anulaciones',
        'monto_neto',
    )
    list_filter = ('fecha', 'agencia', 'usuario')
    search_fields = ('usuario__username', 'agencia__nombre')
    readonly_fields = ('fecha_cierre',)
    date_hierarchy = 'fecha'


@admin.register(Alerta)
class AlertaAdmin(AuditoriaAdminMixin, admin.ModelAdmin):
    list_display = ('mensaje', 'nivel', 'leida', 'fecha_creacion')
    list_filter = ('nivel', 'leida')
    search_fields = ('mensaje',)
    list_editable = ('leida',)
    readonly_fields = ('fecha_creacion',)
