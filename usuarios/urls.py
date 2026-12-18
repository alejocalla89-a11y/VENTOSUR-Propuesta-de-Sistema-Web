"""
URLs para la app Usuarios.
"""

from django.urls import path

from . import views

app_name = 'usuarios'

urlpatterns = [
    # Gestión de usuarios
    path('', views.lista_usuarios, name='lista_usuarios'),
    path('crear/', views.crear_usuario, name='crear_usuario'),
    path('<int:usuario_id>/editar/', views.editar_usuario, name='editar_usuario'),
    path('<int:usuario_id>/eliminar/', views.eliminar_usuario, name='eliminar_usuario'),
    path('<int:usuario_id>/toggle/', views.toggle_usuario, name='toggle_usuario'),
    # Perfil propio
    path('perfil/', views.perfil, name='perfil'),
    path('perfil/password/', views.cambiar_password, name='cambiar_password'),
]
