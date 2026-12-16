from django.contrib import admin
from .models import Agencia, Ruta, Bus, Asiento, Conductor, Salida

admin.site.register([Agencia, Ruta, Bus, Asiento, Conductor, Salida])