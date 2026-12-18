from django.urls import path

from . import views

app_name = 'venta_online'

urlpatterns = [
    path('', views.inicio, name='inicio'),
    path('salidas/', views.resultados, name='salidas'),
    path('salidas/<int:salida_id>/', views.detalle_salida, name='detalle_salida'),
    path('salidas/<int:salida_id>/reservar/', views.reservar, name='reservar'),
    path('reserva/<str:codigo>/', views.detalle_reserva, name='detalle_reserva'),
    path('reserva/<str:codigo>/ticket/', views.ticket, name='ticket'),
    path('reserva/<str:codigo>/pdf/', views.descargar_pdf, name='descargar_pdf'),
    path('consulta/', views.consulta, name='consulta'),
]
