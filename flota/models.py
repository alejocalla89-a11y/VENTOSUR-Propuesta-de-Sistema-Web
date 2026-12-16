from django.db import models
from django.core.exceptions import ValidationError

class Agencia(models.Model):
    nombre = models.CharField(max_length=100)
    ciudad = models.CharField(max_length=100)
    direccion = models.CharField(max_length=200)
    telefono = models.CharField(max_length=20, blank=True)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.nombre} ({self.ciudad})"


class Ruta(models.Model):
    origen = models.ForeignKey(Agencia, on_delete=models.PROTECT, related_name='rutas_origen')
    destino = models.ForeignKey(Agencia, on_delete=models.PROTECT, related_name='rutas_destino')
    precio_pasaje = models.DecimalField(max_digits=8, decimal_places=2)
    tarifa_base_encomienda = models.DecimalField(max_digits=8, decimal_places=2, default=5.00)
    tarifa_kg_encomienda = models.DecimalField(max_digits=8, decimal_places=2, default=2.50)
    duracion_horas = models.DecimalField(max_digits=4, decimal_places=1, default=4.0)
    activo = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['origen', 'destino'], name='unique_ruta_origen_destino')
        ]

    def clean(self):
        if self.origen_id == self.destino_id:
            raise ValidationError("La agencia de origen y destino no pueden ser la misma.")

    def __str__(self):
        return f"{self.origen.ciudad} → {self.destino.ciudad}"


class Bus(models.Model):
    placa = models.CharField(max_length=15, unique=True)
    modelo = models.CharField(max_length=100)
    filas = models.PositiveIntegerField(default=10)
    columnas = models.PositiveIntegerField(default=4)  # Ej: 2 izquierda, pasillo, 2 derecha
    activo = models.BooleanField(default=True)

    @property
    def total_asientos(self):
        return self.filas * self.columnas

    def save(self, *args, **kwargs):
        es_nuevo = self.pk is None
        super().save(*args, **kwargs)
        # Genera el croquis de asientos automáticamente al registrar el bus
        if es_nuevo:
            asientos = []
            numero = 1
            for fila in range(1, self.filas + 1):
                for col in range(1, self.columnas + 1):
                    asientos.append(Asiento(bus=self, numero=numero, fila=fila, columna=col))
                    numero += 1
            Asiento.objects.bulk_create(asientos)

    def __str__(self):
        return f"{self.placa} - {self.modelo} ({self.total_asientos} asientos)"


class Asiento(models.Model):
    bus = models.ForeignKey(Bus, on_delete=models.CASCADE, related_name='asientos')
    numero = models.PositiveIntegerField()
    fila = models.PositiveIntegerField()
    columna = models.PositiveIntegerField()

    class Meta:
        ordering = ['numero']
        constraints = [
            models.UniqueConstraint(fields=['bus', 'numero'], name='unique_asiento_por_bus')
        ]

    def __str__(self):
        return f"Bus {self.bus.placa} - Asiento {self.numero}"


class Conductor(models.Model):
    dni = models.CharField(max_length=8, unique=True)
    nombres = models.CharField(max_length=150)
    licencia = models.CharField(max_length=30, unique=True)
    telefono = models.CharField(max_length=20, blank=True)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.nombres} (Lic: {self.licencia})"


class Salida(models.Model):
    ESTADOS = (
        ('PROGRAMADA', 'Programada'),
        ('EN_CURSO', 'En curso'),
        ('FINALIZADA', 'Finalizada'),
        ('CANCELADA', 'Cancelada'),
    )
    ruta = models.ForeignKey(Ruta, on_delete=models.PROTECT, related_name='salidas')
    bus = models.ForeignKey(Bus, on_delete=models.PROTECT, related_name='salidas')
    conductor = models.ForeignKey(Conductor, on_delete=models.PROTECT, related_name='salidas')
    fecha_hora_salida = models.DateTimeField()
    estado = models.CharField(max_length=15, choices=ESTADOS, default='PROGRAMADA')
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ['-fecha_hora_salida']

    def __str__(self):
        return f"{self.ruta} | {self.fecha_hora_salida.strftime('%d/%m/%Y %H:%M')} | {self.bus.placa}"