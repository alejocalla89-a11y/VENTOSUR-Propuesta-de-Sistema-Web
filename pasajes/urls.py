from django.urls import path

from . import views

app_name = 'pasajes'

urlpatterns = [
    path('salidas/', views.lista_salidas_pasajes, name='salidas'),
    path('salidas/<int:salida_id>/croquis/', views.croquis_salida, name='croquis_salida'),
    path('salidas/<int:salida_id>/manifiesto/', views.manifiesto_pasajeros, name='manifiesto'),
    path('lista/', views.lista_pasajes, name='lista_pasajes'),
    path('abordaje/', views.abordaje_salidas, name='abordaje_salidas'),
    path('abordaje/<int:pasaje_id>/', views.abordaje_pasaje, name='abordaje_pasaje'),
    path('<int:pasaje_id>/confirmar/', views.confirmar_reserva, name='confirmar_reserva'),
    path('<int:pasaje_id>/anular/', views.anular_pasaje, name='anular_pasaje'),
    path('<int:pasaje_id>/postergar/', views.postergar_pasaje, name='postergar_pasaje'),
]
