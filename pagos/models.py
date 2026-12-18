import uuid

from django.db import models
from django.db.models import Q

from pasajes.models import Pasaje


def generar_referencia_pago():
    """Referencia interna única de un intento de pago (``PAGO-XXXXXXXX...``)."""
    return f'PAGO-{uuid.uuid4().hex[:20].upper()}'


class Pago(models.Model):
    """Intento/transacción de pago online asociado a una reserva web."""

    ESTADO_PENDIENTE = 'PENDIENTE'
    ESTADO_APROBADO = 'APROBADO'
    ESTADO_RECHAZADO = 'RECHAZADO'
    ESTADO_CANCELADO = 'CANCELADO'
    ESTADO_REEMBOLSO_PENDIENTE = 'REEMBOLSO_PENDIENTE'

    ESTADOS = (
        (ESTADO_PENDIENTE, 'Pendiente'),
        (ESTADO_APROBADO, 'Aprobado'),
        (ESTADO_RECHAZADO, 'Rechazado'),
        (ESTADO_CANCELADO, 'Cancelado'),
        (ESTADO_REEMBOLSO_PENDIENTE, 'Reembolso pendiente'),
    )

    PROVEEDOR_SIMULADO = 'simulado'
    PROVEEDOR_MERCADOPAGO = 'mercadopago'

    PROVEEDORES = (
        (PROVEEDOR_SIMULADO, 'Simulado (pruebas)'),
        (PROVEEDOR_MERCADOPAGO, 'Mercado Pago'),
    )

    pasaje = models.ForeignKey(Pasaje, on_delete=models.PROTECT, related_name='pagos')
    proveedor = models.CharField(max_length=20, choices=PROVEEDORES)
    referencia = models.CharField(max_length=40, unique=True)
    monto = models.DecimalField(max_digits=8, decimal_places=2)
    moneda = models.CharField(max_length=3, default='PEN')
    estado = models.CharField(max_length=20, choices=ESTADOS, default=ESTADO_PENDIENTE, db_index=True)
    metodo = models.CharField(max_length=40, blank=True)
    external_id = models.CharField(max_length=100, blank=True, db_index=True)
    preference_id = models.CharField(max_length=100, blank=True)
    checkout_url = models.URLField(max_length=500, blank=True)
    payload = models.JSONField(default=dict, blank=True)
    observacion = models.TextField(blank=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    fecha_pago = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Pago online'
        verbose_name_plural = 'Pagos online'
        ordering = ['-fecha_creacion', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['pasaje'],
                condition=Q(estado='APROBADO'),
                name='un_pago_aprobado_por_pasaje',
            )
        ]
        indexes = [
            models.Index(fields=['pasaje', 'estado'], name='pago_pasaje_estado_idx'),
        ]

    @property
    def aprobado(self):
        return self.estado == self.ESTADO_APROBADO

    @property
    def estado_badge(self):
        return {
            self.ESTADO_PENDIENTE: 'warning text-dark',
            self.ESTADO_APROBADO: 'success',
            self.ESTADO_RECHAZADO: 'danger',
            self.ESTADO_CANCELADO: 'secondary',
            self.ESTADO_REEMBOLSO_PENDIENTE: 'dark',
        }.get(self.estado, 'secondary')

    def __str__(self):
        return f'{self.referencia} | {self.pasaje_id} | {self.monto} {self.moneda} ({self.estado})'
