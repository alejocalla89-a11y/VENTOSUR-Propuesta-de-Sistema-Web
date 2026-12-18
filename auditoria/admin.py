from django.contrib import admin

from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    """Los registros de auditoría solo se consultan: no se crean, editan ni borran."""

    list_display = ('fecha', 'usuario_username', 'accion', 'entidad', 'entidad_id', 'descripcion', 'ip')
    list_filter = ('accion', 'entidad')
    search_fields = ('usuario_username', 'descripcion', 'entidad', 'entidad_id')
    readonly_fields = (
        'usuario',
        'usuario_username',
        'accion',
        'entidad',
        'entidad_id',
        'descripcion',
        'datos',
        'ip',
        'user_agent',
        'fecha',
    )
    fields = readonly_fields
    date_hierarchy = 'fecha'
    list_per_page = 50
    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
