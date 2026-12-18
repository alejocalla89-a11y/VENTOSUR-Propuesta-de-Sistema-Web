"""
Servicios de negocio para pasajes (reservas web, códigos y expiración).
"""

import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Pasaje

# Alfabeto sin caracteres ambiguos (0/O, 1/I/L) para códigos dictados por teléfono.
ALFABETO_CODIGO = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'
PATRON_CODIGO_RESERVA = re.compile(r'VS-[A-Z0-9]{8}')
PATRON_DNI = re.compile(r'^\d{8}$')
ESTADOS_SALIDA_ABORDAJE = ('PROGRAMADA', 'EN_CURSO')


class AbordajeError(Exception):
    """Error de negocio al registrar o revertir un abordaje."""


def generar_codigo_reserva():
    """
    Genera un código público único para una reserva web (formato ``VS-XXXXXXXX``).

    Reintenta si el código ya existe; el campo ``codigo`` tiene restricción
    ``unique`` en base de datos como última barrera ante colisiones.
    """
    for _ in range(12):
        sufijo = ''.join(secrets.choice(ALFABETO_CODIGO) for _ in range(8))
        codigo = f'VS-{sufijo}'
        if not Pasaje.objects.filter(codigo=codigo).exists():
            return codigo
    raise RuntimeError('No se pudo generar un código de reserva único.')


def crear_reserva_web(*, salida, asiento, nombre, dni, telefono='', email=''):
    """Crea una reserva ``RESERVADO`` con canal ``WEB`` y su código público."""
    minutos = getattr(settings, 'RESERVA_PASAJE_MINUTOS', 30)
    return Pasaje.objects.create(
        salida=salida,
        asiento=asiento,
        pasajero_dni=dni,
        pasajero_nombre=nombre,
        pasajero_telefono=telefono,
        pasajero_email=email,
        precio=salida.ruta.precio_pasaje,
        estado='RESERVADO',
        canal='WEB',
        codigo=generar_codigo_reserva(),
        vendedor=None,
        fecha_limite_reserva=timezone.now() + timedelta(minutes=minutos),
    )


def expirar_reservas_vencidas(salida=None):
    """
    Marca como ``ANULADO`` las reservas cuyo plazo ya expiró.

    Si se indica ``salida`` solo revisa esa salida. Devuelve la cantidad de
    reservas liberadas.
    """
    qs = Pasaje.objects.filter(
        estado='RESERVADO',
        fecha_limite_reserva__lt=timezone.now(),
    )
    if salida is not None:
        qs = qs.filter(salida=salida)
    return qs.update(
        estado='ANULADO',
        observacion='Reserva vencida automáticamente.',
    )


def expirar_reserva_si_vencida(pasaje):
    """Expira una reserva puntual si ya pasó su fecha límite. Devuelve True si expiró."""
    if pasaje.estado != 'RESERVADO' or not pasaje.fecha_limite_reserva:
        return False
    if pasaje.fecha_limite_reserva > timezone.now():
        return False
    actualizados = Pasaje.objects.filter(pk=pasaje.pk, estado='RESERVADO').update(
        estado='ANULADO',
        observacion='Reserva vencida automáticamente.',
    )
    if actualizados:
        pasaje.estado = 'ANULADO'
        pasaje.observacion = 'Reserva vencida automáticamente.'
    return bool(actualizados)


def extraer_codigo_reserva(texto):
    """
    Extrae un código ``VS-XXXXXXXX`` desde un texto o una URL escaneada.

    Devuelve el código en mayúsculas o una cadena vacía si no lo encuentra.
    """
    coincidencia = PATRON_CODIGO_RESERVA.search((texto or '').upper())
    return coincidencia.group(0) if coincidencia else ''


def evaluar_abordaje(pasaje):
    """
    Indica si un pasaje puede abordarse y, si no, el motivo para el personal.

    Devuelve una tupla ``(puede_abordar, motivo)``.
    """
    if pasaje.estado == 'RESERVADO':
        return False, 'La reserva aún no está confirmada. El pasajero debe pagar o confirmar en taquilla.'
    if pasaje.estado == 'ANULADO':
        return False, 'El boleto está anulado y no es válido para abordar.'
    if pasaje.estado == 'POSTERGADO':
        return False, 'Este boleto fue postergado; usar el boleto de la nueva salida.'
    if pasaje.estado != 'VENDIDO':
        return False, 'El boleto no está en un estado válido para abordar.'
    if pasaje.fecha_abordaje:
        return False, 'El abordaje de este boleto ya fue registrado.'
    if not pasaje.salida.activo or pasaje.salida.estado == 'CANCELADA':
        return False, 'La salida fue cancelada; no se puede registrar el abordaje.'
    if pasaje.salida.estado == 'FINALIZADA':
        return False, 'La salida ya finalizó; no se puede registrar el abordaje.'
    if pasaje.salida.estado not in ESTADOS_SALIDA_ABORDAJE:
        return False, 'La salida no está habilitada para abordaje.'
    return True, ''


def registrar_abordaje(pasaje_id, usuario):
    """
    Registra el abordaje de un boleto ``VENDIDO`` de forma atómica.

    Bloquea la fila del pasaje (``select_for_update``) y vuelve a evaluar las
    reglas para evitar que dos escaneos simultáneos registren el mismo abordaje.
    """
    with transaction.atomic():
        pasaje = Pasaje.objects.select_for_update().select_related('salida', 'asiento').get(pk=pasaje_id)
        puede, motivo = evaluar_abordaje(pasaje)
        if not puede:
            raise AbordajeError(motivo)
        pasaje.fecha_abordaje = timezone.now()
        pasaje.abordado_por = usuario
        pasaje.save(update_fields=['fecha_abordaje', 'abordado_por'])
        return pasaje


def revertir_abordaje(pasaje_id):
    """Revierte un abordaje registrado por error (corrección autorizada)."""
    with transaction.atomic():
        pasaje = Pasaje.objects.select_for_update().get(pk=pasaje_id)
        if not pasaje.fecha_abordaje:
            raise AbordajeError('El boleto no tiene un abordaje registrado.')
        pasaje.fecha_abordaje = None
        pasaje.abordado_por = None
        pasaje.save(update_fields=['fecha_abordaje', 'abordado_por'])
        return pasaje


def enmascarar_dni(dni):
    """Devuelve el DNI ocultando los dígitos centrales (ej: ``70****11``)."""
    dni = (dni or '').strip()
    if len(dni) < 4:
        return '****'
    return f'{dni[:2]}****{dni[-2:]}'


def enmascarar_telefono(telefono):
    """Oculta parte del teléfono para mostrarlo en pantallas públicas."""
    telefono = (telefono or '').strip()
    if len(telefono) < 4:
        return ''
    if len(telefono) <= 6:
        return f'***{telefono[-2:]}'
    return f'{telefono[:2]}***{telefono[-2:]}'


def enmascarar_email(email):
    """Oculta el usuario del correo (ej: ``an***@correo.com``)."""
    email = (email or '').strip()
    if '@' not in email:
        return ''
    usuario, dominio = email.split('@', 1)
    if len(usuario) <= 2:
        return f'***@{dominio}'
    return f'{usuario[:2]}***@{dominio}'
