from django.urls import path

from . import views

app_name = 'encomiendas'

urlpatterns = [
    path('', views.lista_encomiendas, name='lista'),
    path('registrar/', views.registrar_encomienda, name='registrar'),
    path('<int:encomienda_id>/avanzar/', views.avanzar_estado, name='avanzar'),
    path('<int:encomienda_id>/baja/', views.baja_encomienda, name='baja'),
]
