from decimal import Decimal
from django.db import models
from django.conf import settings
from django.utils import timezone
from flota.models import Ruta, Salida

class Encomienda(models.Model):
    ESTADOS = (
        ('RECIBIDA', 'Recibida'),
        ('EN_TRANSITO', 'En tránsito'),
        ('EN_DESTINO', 'En destino'),
        ('ENTREGADA', 'Entregada'),
    )

    codigo_guia = models.CharField(max_length=20, unique=True, editable=False)
    ruta = models.ForeignKey(Ruta, on_delete=models.PROTECT, related_name='encomiendas')
    salida = models.ForeignKey(
        Salida,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='encomiendas'
    )
    remitente_dni = models.CharField(max_length=8)
    remitente_nombre = models.CharField(max_length=150)
    destinatario_dni = models.CharField(max_length=8)
    destinatario_nombre = models.CharField(max_length=150)
    destinatario_telefono = models.CharField(max_length=20, blank=True)
    descripcion = models.CharField(max_length=250)
    peso_kg = models.DecimalField(max_digits=6, decimal_places=2)
    monto = models.DecimalField(max_digits=8, decimal_places=2, blank=True)
    estado = models.CharField(max_length=15, choices=ESTADOS, default='RECIBIDA')
    encargado = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='encomiendas_registradas'
    )
    fecha_registro = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ['-fecha_registro']

    def calcular_tarifa(self):
        peso_facturable = max(Decimal(self.peso_kg), Decimal('1.00'))
        return self.ruta.tarifa_base_encomienda + (peso_facturable * self.ruta.tarifa_kg_encomienda)

    def save(self, *args, **kwargs):
        if not self.codigo_guia:
            anio = timezone.now().year
            ultimo = Encomienda.objects.order_by('-id').first()
            siguiente_id = (ultimo.id + 1) if ultimo else 1
            self.codigo_guia = f"ENC-{anio}-{siguiente_id:04d}"
        if not self.monto:
            self.monto = self.calcular_tarifa()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.codigo_guia} | {self.ruta} ({self.get_estado_display()})"