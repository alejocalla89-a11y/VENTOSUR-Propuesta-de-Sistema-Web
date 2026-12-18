"""
URLs para la app Flota.
"""

from django.urls import path

from . import views

app_name = 'flota'

urlpatterns = [
    # Dashboard
    path('', views.dashboard_flota, name='dashboard'),
    # Agencias
    path('agencias/', views.lista_agencias, name='lista_agencias'),
    path('agencias/crear/', views.crear_agencia, name='crear_agencia'),
    path('agencias/<int:agencia_id>/editar/', views.editar_agencia, name='editar_agencia'),
    path('agencias/<int:agencia_id>/eliminar/', views.eliminar_agencia, name='eliminar_agencia'),
    path('agencias/<int:agencia_id>/toggle/', views.toggle_agencia, name='toggle_agencia'),
    # Rutas
    path('rutas/', views.lista_rutas, name='lista_rutas'),
    path('rutas/crear/', views.crear_ruta, name='crear_ruta'),
    path('rutas/<int:ruta_id>/editar/', views.editar_ruta, name='editar_ruta'),
    path('rutas/<int:ruta_id>/eliminar/', views.eliminar_ruta, name='eliminar_ruta'),
    path('rutas/<int:ruta_id>/toggle/', views.toggle_ruta, name='toggle_ruta'),
    # Buses
    path('buses/', views.lista_buses, name='lista_buses'),
    path('buses/crear/', views.crear_bus, name='crear_bus'),
    path('buses/<int:bus_id>/editar/', views.editar_bus, name='editar_bus'),
    path('buses/<int:bus_id>/eliminar/', views.eliminar_bus, name='eliminar_bus'),
    path('buses/<int:bus_id>/', views.detalle_bus, name='detalle_bus'),
    path('buses/<int:bus_id>/toggle/', views.toggle_bus, name='toggle_bus'),
    # Conductores
    path('conductores/', views.lista_conductores, name='lista_conductores'),
    path('conductores/crear/', views.crear_conductor, name='crear_conductor'),
    path('conductores/<int:conductor_id>/editar/', views.editar_conductor, name='editar_conductor'),
    path('conductores/<int:conductor_id>/eliminar/', views.eliminar_conductor, name='eliminar_conductor'),
    path('conductores/<int:conductor_id>/toggle/', views.toggle_conductor, name='toggle_conductor'),
    # Salidas
    path('salidas/', views.lista_salidas, name='lista_salidas'),
    path('salidas/crear/', views.crear_salida, name='crear_salida'),
    path('salidas/<int:salida_id>/editar/', views.editar_salida, name='editar_salida'),
    path('salidas/<int:salida_id>/cancelar/', views.cancelar_salida, name='cancelar_salida'),
    path('salidas/<int:salida_id>/cambiar-estado/', views.cambiar_estado_salida, name='cambiar_estado_salida'),
]
