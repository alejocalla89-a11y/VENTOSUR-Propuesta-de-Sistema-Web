"""
Configuración de la app de venta online pública.
"""

from django.apps import AppConfig


class VentaOnlineConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'venta_online'
    verbose_name = 'Venta online'
