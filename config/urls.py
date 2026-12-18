"""
URL configuration for VentoSur project.
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from django.views.generic import RedirectView

from encomiendas.views import seguimiento_publico
from finanzas.views import dashboard

# Admin site personalizado
admin.site.site_header = 'VentoSur - Administración'
admin.site.site_title = 'VentoSur Admin'
admin.site.index_title = 'Panel de Administración'

urlpatterns = [
    # Admin con URL configurable (seguridad por obscuridad)
    path(settings.ADMIN_URL, admin.site.urls),
    # Auth
    path(
        'login/',
        auth_views.LoginView.as_view(template_name='login.html', redirect_authenticated_user=True),
        name='login',
    ),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    # Sitio público (sin login): la raíz lleva a la tienda de pasajes
    path('', RedirectView.as_view(pattern_name='venta_online:inicio', permanent=False), name='home'),
    # Panel interno (requiere login de personal)
    path('panel/', dashboard, name='dashboard'),
    path('seguimiento/', seguimiento_publico, name='seguimiento_publico'),
    path('online/pagos/', include('pagos.urls')),
    path('online/', include('venta_online.urls')),
    # Apps
    path('pasajes/', include('pasajes.urls')),
    path('encomiendas/', include('encomiendas.urls')),
    path('finanzas/', include('finanzas.urls')),
    path('flota/', include('flota.urls')),
    path('usuarios/', include('usuarios.urls')),
    path('auditoria/', include('auditoria.urls')),
]

# Health check endpoint (sin autenticación)
urlpatterns += [
    path('health/', include('config.health_urls')),
]

# Static y media files en desarrollo
if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

    # Debug toolbar
    if 'debug_toolbar' in settings.INSTALLED_APPS:
        import debug_toolbar

        urlpatterns = [
            path('__debug__/', include(debug_toolbar.urls)),
        ] + urlpatterns

# Error handlers personalizados
handler400 = 'config.views.bad_request'
handler403 = 'config.views.permission_denied'
handler404 = 'config.views.page_not_found'
handler500 = 'config.views.server_error'
