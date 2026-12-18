"""
Configuración de la app config (comandos de gestión y utilidades globales).
"""

from django.apps import AppConfig


class ConfigConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'config'
    verbose_name = 'Configuración del Sistema'
