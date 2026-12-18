from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from auditoria.admin_mixins import AuditoriaAdminMixin

from .models import Usuario


@admin.register(Usuario)
class CustomUserAdmin(AuditoriaAdminMixin, UserAdmin):
    fieldsets = UserAdmin.fieldsets + (('Datos de Transporte', {'fields': ('rol', 'agencia', 'dni')}),)
    add_fieldsets = UserAdmin.add_fieldsets + (('Datos de Transporte', {'fields': ('rol', 'agencia', 'dni')}),)
    list_display = ('username', 'first_name', 'last_name', 'rol', 'agencia', 'dni', 'is_active', 'is_staff')
    list_filter = ('rol', 'agencia', 'is_active', 'is_staff')
    search_fields = ('username', 'first_name', 'last_name', 'email', 'dni')
    list_editable = ('rol', 'agencia', 'is_active')
    ordering = ('username',)
