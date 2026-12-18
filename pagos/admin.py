from django.contrib import admin

from .models import Pago


@admin.register(Pago)
class PagoAdmin(admin.ModelAdmin):
    """Los pagos se consultan en modo solo lectura (los crea la pasarela)."""

    list_display = (
        'referencia',
        'pasaje',
        'proveedor',
        'monto',
        'moneda',
        'estado',
        'metodo',
        'external_id',
        'fecha_creacion',
        'fecha_pago',
    )
    list_filter = ('estado', 'proveedor', 'moneda', 'metodo')
    search_fields = ('referencia', 'external_id', 'preference_id', 'pasaje__codigo', 'pasaje__pasajero_nombre')
    readonly_fields = (
        'pasaje',
        'proveedor',
        'referencia',
        'monto',
        'moneda',
        'estado',
        'metodo',
        'external_id',
        'preference_id',
        'checkout_url',
        'payload',
        'observacion',
        'fecha_creacion',
        'fecha_actualizacion',
        'fecha_pago',
    )
    fields = readonly_fields
    date_hierarchy = 'fecha_creacion'
    list_per_page = 50
    list_select_related = ('pasaje',)
    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
