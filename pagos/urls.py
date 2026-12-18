from django.urls import path

from . import views

app_name = 'pagos'

urlpatterns = [
    path('reserva/<str:codigo>/pagar/', views.iniciar_pago, name='iniciar'),
    path('simulado/<str:referencia>/', views.simulado_checkout, name='simulado_checkout'),
    path('retorno/', views.retorno_pago, name='retorno'),
    path('webhook/', views.webhook, name='webhook'),
]
