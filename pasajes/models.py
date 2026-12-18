from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from flota.models import Asiento, Salida


class Pasaje(models.Model):
    ESTADOS = (
        ('RESERVADO', 'Reservado'),
        ('VENDIDO', 'Vendido'),
        ('ANULADO', 'Anulado'),
        ('POSTERGADO', 'Postergado'),
    )

    CANALES = (
        ('TAQUILLA', 'Taquilla'),
        ('WEB', 'Venta online'),
    )

    salida = models.ForeignKey(Salida, on_delete=models.PROTECT, related_name='pasajes')
    asiento = models.ForeignKey(Asiento, on_delete=models.PROTECT, related_name='pasajes')
    pasajero_dni = models.CharField(max_length=8)
    pasajero_nombre = models.CharField(max_length=150)
    pasajero_telefono = models.CharField(max_length=20, blank=True)
    pasajero_email = models.EmailField(blank=True, verbose_name='Correo del pasajero')
    precio = models.DecimalField(max_digits=8, decimal_places=2)
    estado = models.CharField(max_length=15, choices=ESTADOS, default='VENDIDO')
    canal = models.CharField(max_length=10, choices=CANALES, default='TAQUILLA', db_index=True)
    codigo = models.CharField(
        max_length=20,
        unique=True,
        null=True,
        blank=True,
        help_text='Código público de la reserva web (ej: TJ-AB12CD34).',
    )
    vendedor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='pasajes_vendidos',
        null=True,
        blank=True,
        help_text='Vacío en ventas/reservas hechas por el cliente desde la web.',
    )
    fecha_emision = models.DateTimeField(auto_now_add=True)
    fecha_limite_reserva = models.DateTimeField(null=True, blank=True)
    pasaje_anterior = models.OneToOneField(
        'self', on_delete=models.SET_NULL, null=True, blank=True, related_name='pasaje_postergado_a'
    )
    observacion = models.TextField(blank=True)
    fecha_abordaje = models.DateTimeField(
        null=True,
        blank=True,
        help_text='Momento en que el pasajero abordó el bus (verificación QR en staff).',
    )
    abordado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='pasajes_abordados',
        null=True,
        blank=True,
        help_text='Usuario que registró el abordaje.',
    )

    class Meta:
        ordering = ['-fecha_emision']
        constraints = [
            # Evita sobreventa: solo un pasaje activo (VENDIDO o RESERVADO) por salida y asiento
            models.UniqueConstraint(
                fields=['salida', 'asiento'],
                condition=Q(estado__in=['RESERVADO', 'VENDIDO']),
                name='unique_asiento_activo_por_salida',
            )
        ]

    def save(self, *args, **kwargs):
        if self.estado == 'RESERVADO' and not self.fecha_limite_reserva:
            minutos = getattr(settings, 'RESERVA_PASAJE_MINUTOS', 30)
            self.fecha_limite_reserva = timezone.now() + timedelta(minutes=minutos)
        super().save(*args, **kwargs)

    @property
    def es_web(self):
        return self.canal == 'WEB'

    @property
    def ultimo_pago(self):
        """Último intento de pago online del pasaje (usa el prefetch si existe)."""
        pagos = list(self.pagos.all())
        return pagos[0] if pagos else None

    @property
    def pago_aprobado(self):
        """Pago online aprobado del pasaje, si existe."""
        for pago in self.pagos.all():
            if pago.estado == 'APROBADO':
                return pago
        return None

    @property
    def abordado(self):
        """True si el abordaje ya fue registrado por el personal."""
        return bool(self.fecha_abordaje)

    @property
    def reserva_vencida(self):
        """True si es una reserva activa cuyo plazo ya expiró."""
        return bool(
            self.estado == 'RESERVADO' and self.fecha_limite_reserva and self.fecha_limite_reserva <= timezone.now()
        )

    @property
    def puede_anular_o_postergar(self):
        """Regla de negocio: permitido hasta 2 horas antes de la salida y sin abordaje registrado."""
        if self.estado not in ['VENDIDO', 'RESERVADO'] or self.fecha_abordaje:
            return False
        limite = self.salida.fecha_hora_salida - timedelta(hours=2)
        return timezone.now() < limite

    def __str__(self):
        return f'Boleto #{self.id} | {self.pasajero_nombre} | Asiento {self.asiento.numero} ({self.estado})'
