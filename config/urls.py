from django.contrib import admin
from django.urls import path
from django.contrib.auth import views as auth_views
from finanzas.views import dashboard
from encomiendas.views import seguimiento_publico
from django.urls import path, include

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', dashboard, name='dashboard'),
    path('login/', auth_views.LoginView.as_view(template_name='login.html'), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('seguimiento/', seguimiento_publico, name='seguimiento_publico'),
    path('pasajes/', include('pasajes.urls')),
    path('encomiendas/', include('encomiendas.urls')),
    path('finanzas/', include('finanzas.urls')),
]