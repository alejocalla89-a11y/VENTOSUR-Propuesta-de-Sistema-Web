from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import Usuario

@admin.register(Usuario)
class CustomUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (
        ('Datos de Transporte', {'fields': ('rol', 'agencia', 'dni')}),
    )
    list_display = ('username', 'first_name', 'last_name', 'rol', 'agencia', 'is_active')