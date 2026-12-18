"""
Modelo de auditoría de acciones del sistema.

Cada registro guarda quién realizó una acción, sobre qué entidad, cuándo y
desde qué IP/dispositivo, junto con datos adicionales en formato JSON.
Los registros son inmutables: no deben editarse una vez creados.
"""

import json

from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    """Registro inmutable de las acciones relevantes realizadas en el sistema."""

    # Autenticación
    ACCION_LOGIN = 'LOGIN'
    ACCION_LOGOUT = 'LOGOUT'
    ACCION_LOGIN_FALLIDO = 'LOGIN_FALLIDO'
    ACCION_CAMBIO_PASSWORD = 'CAMBIO_PASSWORD'

    # Operaciones CRUD
    ACCION_CREAR = 'CREAR'
    ACCION_EDITAR = 'EDITAR'
    ACCION_ELIMINAR = 'ELIMINAR'
    ACCION_ACTIVAR = 'ACTIVAR'
    ACCION_DESACTIVAR = 'DESACTIVAR'

    # Operaciones de negocio
    ACCION_VENTA_PASAJE = 'VENTA_PASAJE'
    ACCION_RESERVA_PASAJE = 'RESERVA_PASAJE'
    ACCION_RESERVA_WEB = 'RESERVA_WEB'
    ACCION_PAGO_INICIADO = 'PAGO_INICIADO'
    ACCION_PAGO_CONFIRMADO = 'PAGO_CONFIRMADO'
    ACCION_PAGO_RECHAZADO = 'PAGO_RECHAZADO'
    ACCION_PAGO_OBSERVADO = 'PAGO_OBSERVADO'
    ACCION_CONFIRMAR_RESERVA = 'CONFIRMAR_RESERVA'
    ACCION_ANULAR_PASAJE = 'ANULAR_PASAJE'
    ACCION_POSTERGAR_PASAJE = 'POSTERGAR_PASAJE'
    ACCION_ABORDAJE = 'ABORDAJE'
    ACCION_REVERTIR_ABORDAJE = 'REVERTIR_ABORDAJE'
    ACCION_REGISTRAR_ENCOMIENDA = 'REGISTRAR_ENCOMIENDA'
    ACCION_AVANZAR_ENCOMIENDA = 'AVANZAR_ENCOMIENDA'
    ACCION_BAJA_ENCOMIENDA = 'BAJA_ENCOMIENDA'
    ACCION_CIERRE_CAJA = 'CIERRE_CAJA'
    ACCION_CANCELAR_SALIDA = 'CANCELAR_SALIDA'
    ACCION_CAMBIAR_ESTADO_SALIDA = 'CAMBIAR_ESTADO_SALIDA'
    ACCION_CAMBIO_PRECIO = 'CAMBIO_PRECIO'
    ACCION_EXPORTAR_REPORTE = 'EXPORTAR_REPORTE'

    ACCIONES = (
        (ACCION_LOGIN, 'Inicio de sesión'),
        (ACCION_LOGOUT, 'Cierre de sesión'),
        (ACCION_LOGIN_FALLIDO, 'Intento de login fallido'),
        (ACCION_CAMBIO_PASSWORD, 'Cambio de contraseña'),
        (ACCION_CREAR, 'Crear'),
        (ACCION_EDITAR, 'Editar'),
        (ACCION_ELIMINAR, 'Eliminar'),
        (ACCION_ACTIVAR, 'Activar'),
        (ACCION_DESACTIVAR, 'Desactivar'),
        (ACCION_VENTA_PASAJE, 'Venta de pasaje'),
        (ACCION_RESERVA_PASAJE, 'Reserva de pasaje'),
        (ACCION_RESERVA_WEB, 'Reserva web'),
        (ACCION_PAGO_INICIADO, 'Pago online iniciado'),
        (ACCION_PAGO_CONFIRMADO, 'Pago online confirmado'),
        (ACCION_PAGO_RECHAZADO, 'Pago online rechazado'),
        (ACCION_PAGO_OBSERVADO, 'Pago online observado'),
        (ACCION_CONFIRMAR_RESERVA, 'Confirmación de reserva'),
        (ACCION_ANULAR_PASAJE, 'Anulación de pasaje'),
        (ACCION_POSTERGAR_PASAJE, 'Postergación de pasaje'),
        (ACCION_ABORDAJE, 'Abordaje registrado'),
        (ACCION_REVERTIR_ABORDAJE, 'Abordaje revertido'),
        (ACCION_REGISTRAR_ENCOMIENDA, 'Registro de encomienda'),
        (ACCION_AVANZAR_ENCOMIENDA, 'Avance de encomienda'),
        (ACCION_BAJA_ENCOMIENDA, 'Baja de encomienda'),
        (ACCION_CIERRE_CAJA, 'Cierre de caja'),
        (ACCION_CANCELAR_SALIDA, 'Cancelación de salida'),
        (ACCION_CAMBIAR_ESTADO_SALIDA, 'Cambio de estado de salida'),
        (ACCION_CAMBIO_PRECIO, 'Cambio de precio'),
        (ACCION_EXPORTAR_REPORTE, 'Exportación de reporte'),
    )

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='registros_auditoria',
        verbose_name='Usuario',
    )
    usuario_username = models.CharField(max_length=150, blank=True, default='', verbose_name='Nombre de usuario')
    accion = models.CharField(max_length=30, choices=ACCIONES, db_index=True, verbose_name='Acción')
    entidad = models.CharField(max_length=50, blank=True, default='', verbose_name='Entidad')
    entidad_id = models.CharField(max_length=50, blank=True, default='', verbose_name='ID de entidad')
    descripcion = models.CharField(max_length=255, verbose_name='Descripción')
    datos = models.JSONField(default=dict, blank=True, verbose_name='Datos adicionales')
    ip = models.GenericIPAddressField(null=True, blank=True, verbose_name='IP')
    user_agent = models.CharField(max_length=255, blank=True, default='', verbose_name='User-Agent')
    fecha = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name='Fecha')

    class Meta:
        verbose_name = 'Registro de auditoría'
        verbose_name_plural = 'Registros de auditoría'
        ordering = ['-fecha', '-id']
        indexes = [
            models.Index(fields=['entidad', 'entidad_id'], name='audit_entidad_idx'),
            models.Index(fields=['usuario_username'], name='audit_username_idx'),
        ]

    def save(self, *args, **kwargs):
        # Append-only: un registro de auditoría no se modifica una vez creado.
        if self.pk is not None:
            raise ValueError('Los registros de auditoría son inmutables y no pueden modificarse.')
        super().save(*args, **kwargs)

    @property
    def accion_badge(self):
        """Clase de color Bootstrap según la categoría de la acción."""
        if self.accion == self.ACCION_LOGIN_FALLIDO:
            return 'danger'
        if self.accion in {self.ACCION_LOGIN, self.ACCION_LOGOUT, self.ACCION_PAGO_INICIADO}:
            return 'info'
        if self.accion == self.ACCION_CAMBIO_PASSWORD:
            return 'warning'
        if self.accion in {self.ACCION_PAGO_OBSERVADO, self.ACCION_REVERTIR_ABORDAJE}:
            return 'warning'
        if self.accion in {self.ACCION_PAGO_RECHAZADO}:
            return 'danger'
        if self.accion in {
            self.ACCION_CREAR,
            self.ACCION_ACTIVAR,
            self.ACCION_VENTA_PASAJE,
            self.ACCION_RESERVA_PASAJE,
            self.ACCION_RESERVA_WEB,
            self.ACCION_PAGO_CONFIRMADO,
            self.ACCION_CONFIRMAR_RESERVA,
            self.ACCION_ABORDAJE,
            self.ACCION_REGISTRAR_ENCOMIENDA,
            self.ACCION_AVANZAR_ENCOMIENDA,
            self.ACCION_CIERRE_CAJA,
        }:
            return 'success'
        if self.accion in {
            self.ACCION_EDITAR,
            self.ACCION_POSTERGAR_PASAJE,
            self.ACCION_CAMBIAR_ESTADO_SALIDA,
            self.ACCION_CAMBIO_PRECIO,
            self.ACCION_EXPORTAR_REPORTE,
        }:
            return 'primary'
        if self.accion in {
            self.ACCION_ELIMINAR,
            self.ACCION_DESACTIVAR,
            self.ACCION_ANULAR_PASAJE,
            self.ACCION_BAJA_ENCOMIENDA,
            self.ACCION_CANCELAR_SALIDA,
        }:
            return 'danger'
        return 'secondary'

    @property
    def accion_icono(self):
        """Nombre del icono de Bootstrap Icons para la acción."""
        iconos = {
            self.ACCION_LOGIN: 'box-arrow-in-right',
            self.ACCION_LOGOUT: 'box-arrow-right',
            self.ACCION_LOGIN_FALLIDO: 'exclamation-triangle',
            self.ACCION_CAMBIO_PASSWORD: 'key',
            self.ACCION_CREAR: 'plus-circle',
            self.ACCION_EDITAR: 'pencil-square',
            self.ACCION_ELIMINAR: 'trash',
            self.ACCION_ACTIVAR: 'play-circle',
            self.ACCION_DESACTIVAR: 'pause-circle',
            self.ACCION_VENTA_PASAJE: 'ticket-perforated',
            self.ACCION_RESERVA_PASAJE: 'bookmark-plus',
            self.ACCION_RESERVA_WEB: 'globe2',
            self.ACCION_PAGO_INICIADO: 'credit-card',
            self.ACCION_PAGO_CONFIRMADO: 'credit-card-2-front',
            self.ACCION_PAGO_RECHAZADO: 'x-octagon',
            self.ACCION_PAGO_OBSERVADO: 'exclamation-diamond',
            self.ACCION_CONFIRMAR_RESERVA: 'check-circle',
            self.ACCION_ANULAR_PASAJE: 'x-circle',
            self.ACCION_POSTERGAR_PASAJE: 'arrow-repeat',
            self.ACCION_ABORDAJE: 'qr-code',
            self.ACCION_REVERTIR_ABORDAJE: 'arrow-counterclockwise',
            self.ACCION_REGISTRAR_ENCOMIENDA: 'box-seam',
            self.ACCION_AVANZAR_ENCOMIENDA: 'truck',
            self.ACCION_BAJA_ENCOMIENDA: 'box-arrow-down',
            self.ACCION_CIERRE_CAJA: 'cash-stack',
            self.ACCION_CANCELAR_SALIDA: 'slash-circle',
            self.ACCION_CAMBIAR_ESTADO_SALIDA: 'arrow-left-right',
            self.ACCION_CAMBIO_PRECIO: 'currency-dollar',
            self.ACCION_EXPORTAR_REPORTE: 'file-earmark-arrow-down',
        }
        return iconos.get(self.accion, 'activity')

    @property
    def datos_json(self):
        """Datos adicionales formateados para mostrarlos en pantalla."""
        return json.dumps(self.datos or {}, ensure_ascii=False, indent=2, default=str)

    def __str__(self):
        fecha = self.fecha.strftime('%d/%m/%Y %H:%M') if self.fecha else 'sin fecha'
        username = self.usuario_username or 'Anónimo'
        return f'[{fecha}] {username} - {self.get_accion_display()} - {self.descripcion}'
