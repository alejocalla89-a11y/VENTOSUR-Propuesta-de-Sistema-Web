from django.db import models
from django.db.models import Q
from django.conf import settings
from django.utils import timezone
from datetime import timedelta
from flota.models import Salida, Asiento

class Pasaje(models.Model):
    ESTADOS = (
        ('RESERVADO', 'Reservado'),
        ('VENDIDO', 'Vendido'),
        ('ANULADO', 'Anulado'),
        ('POSTERGADO', 'Postergado'),
    )

    salida = models.ForeignKey(Salida, on_delete=models.PROTECT, related_name='pasajes')
    asiento = models.ForeignKey(Asiento, on_delete=models.PROTECT, related_name='pasajes')
    pasajero_dni = models.CharField(max_length=8)
    pasajero_nombre = models.CharField(max_length=150)
    pasajero_telefono = models.CharField(max_length=20, blank=True)
    precio = models.DecimalField(max_digits=8, decimal_places=2)
    estado = models.CharField(max_length=15, choices=ESTADOS, default='VENDIDO')
    vendedor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='pasajes_vendidos'
    )
    fecha_emision = models.DateTimeField(auto_now_add=True)
    fecha_limite_reserva = models.DateTimeField(null=True, blank=True)
    pasaje_anterior = models.OneToOneField(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='pasaje_postergado_a'
    )
    observacion = models.TextField(blank=True)

    class Meta:
        ordering = ['-fecha_emision']
        constraints = [
            # Evita sobreventa: solo un pasaje activo (VENDIDO o RESERVADO) por salida y asiento
            models.UniqueConstraint(
                fields=['salida', 'asiento'],
                condition=Q(estado__in=['RESERVADO', 'VENDIDO']),
                name='unique_asiento_activo_por_salida'
            )
        ]

    def save(self, *args, **kwargs):
        if self.estado == 'RESERVADO' and not self.fecha_limite_reserva:
            self.fecha_limite_reserva = timezone.now() + timedelta(minutes=30)
        super().save(*args, **kwargs)

    @property
    def puede_anular_o_postergar(self):
        """Regla de negocio: permitido hasta 2 horas antes de la salida."""
        if self.estado not in ['VENDIDO', 'RESERVADO']:
            return False
        limite = self.salida.fecha_hora_salida - timedelta(hours=2)
        return timezone.now() < limite

    def __str__(self):
        return f"Boleto #{self.id} | {self.pasajero_nombre} | Asiento {self.asiento.numero} ({self.estado})"