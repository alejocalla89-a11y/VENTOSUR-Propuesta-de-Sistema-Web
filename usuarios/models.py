from django.contrib.auth.models import AbstractUser
from django.db import models

class Usuario(AbstractUser):
    ROLES = (
        ('ADMIN', 'Administrador'),
        ('JEFE', 'Jefe de Agencia'),
        ('BOLETERO', 'Boletero'),
        ('ENCOMIENDAS', 'Encargado de Encomiendas'),
    )
    rol = models.CharField(max_length=20, choices=ROLES, default='BOLETERO')
    agencia = models.ForeignKey(
        'flota.Agencia',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='usuarios'
    )
    dni = models.CharField(max_length=8, unique=True, null=True, blank=True)

    def __str__(self):
        return f"{self.username} ({self.get_rol_display()})"