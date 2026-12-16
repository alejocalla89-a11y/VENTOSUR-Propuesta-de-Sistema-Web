from django.db import models
from django.conf import settings
from flota.models import Agencia

class CierreCaja(models.Model):
    fecha = models.DateField()
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='cierres_caja'
    )
    agencia = models.ForeignKey(Agencia, on_delete=models.PROTECT, related_name='cierres_caja')
    total_pasajes = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    total_encomiendas = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    total_anulaciones = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    monto_neto = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    observaciones = models.TextField(blank=True)
    fecha_cierre = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-fecha', '-fecha_cierre']
        constraints = [
            models.UniqueConstraint(
                fields=['fecha', 'usuario', 'agencia'],
                name='unique_cierre_diario_usuario_agencia'
            )
        ]

    def __str__(self):
        return f"Cierre {self.fecha} | {self.usuario.username} | {self.agencia.nombre}"


class Alerta(models.Model):
    NIVELES = (
        ('INFO', 'Informativa'),
        ('WARNING', 'Advertencia'),
        ('DANGER', 'Urgente'),
    )
    mensaje = models.CharField(max_length=255)
    nivel = models.CharField(max_length=10, choices=NIVELES, default='INFO')
    leida = models.BooleanField(default=False)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-fecha_creacion']

    def __str__(self):
        return f"[{self.nivel}] {self.mensaje}"