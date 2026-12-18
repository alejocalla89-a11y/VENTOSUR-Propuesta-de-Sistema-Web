from django.urls import path

from . import views

app_name = 'finanzas'

urlpatterns = [
    path('cierre-caja/', views.cierre_caja, name='cierre_caja'),
    path('reportes/', views.reportes, name='reportes'),
]
