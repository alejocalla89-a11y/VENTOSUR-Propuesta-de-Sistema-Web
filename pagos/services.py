"""
Servicios de negocio para pagos online: inicio de checkout, procesamiento
idempotente de resultados, conciliación de retornos y verificación de montos.
"""

import logging
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from auditoria.models import AuditLog
from auditoria.services import registrar_auditoria
from pasajes.models import Pasaje
from pasajes.services import expirar_reserva_si_vencida

from .models import Pago, generar_referencia_pago
from .providers import PagoOnlineError, obtener_proveedor

logger = logging.getLogger('apps.pagos')

ESTADOS_FINALES = {
    Pago.ESTADO_APROBADO,
    Pago.ESTADO_RECHAZADO,
    Pago.ESTADO_CANCELADO,
    Pago.ESTADO_REEMBOLSO_PENDIENTE,
}


def _nueva_referencia():
    for _ in range(10):
        referencia = generar_referencia_pago()
        if not Pago.objects.filter(referencia=referencia).exists():
            return referencia
    raise RuntimeError('No se pudo generar una referencia de pago única.')  # pragma: no cover


def _append_observacion(pasaje, texto):
    actual = (pasaje.observacion or '').strip()
    if texto in actual:
        return
    pasaje.observacion = f'{actual} {texto}'.strip()
    pasaje.save(update_fields=['observacion'])


def coincide_monto(pago, datos):
    """Verifica que el monto y la moneda informados por la pasarela coincidan."""
    try:
        monto = Decimal(str(datos.get('monto'))).quantize(Decimal('0.01'))
    except (InvalidOperation, TypeError, ValueError):
        return False
    moneda = str(datos.get('moneda') or '').strip().upper()
    return monto == pago.monto and moneda == pago.moneda.upper()


def iniciar_pago_online(*, request, pasaje):
    """
    Crea un intento de pago ``PENDIENTE`` y solicita el checkout al proveedor.

    Devuelve el ``Pago`` con ``checkout_url`` listo para redirigir al cliente.
    Si el proveedor falla, el pago queda ``CANCELADO`` con la observación del
    error y se relanza ``PagoOnlineError``.
    """
    expirar_reserva_si_vencida(pasaje)
    if pasaje.canal != 'WEB' or not pasaje.codigo:
        raise PagoOnlineError('Solo las reservas web pueden pagarse en línea.')
    if pasaje.estado == 'VENDIDO':
        raise PagoOnlineError('Esta reserva ya está confirmada.')
    if pasaje.estado != 'RESERVADO':
        raise PagoOnlineError('La reserva ya no está activa. Vuelve a reservar tu asiento.')

    proveedor = obtener_proveedor()
    pago = Pago.objects.create(
        pasaje=pasaje,
        proveedor=proveedor.nombre,
        referencia=_nueva_referencia(),
        monto=pasaje.precio,
        moneda=getattr(settings, 'PAGOS_MONEDA', 'PEN'),
        estado=Pago.ESTADO_PENDIENTE,
    )
    try:
        resultado = proveedor.crear_checkout(pago, request)
    except PagoOnlineError as exc:
        pago.estado = Pago.ESTADO_CANCELADO
        pago.observacion = str(exc)[:500]
        pago.save(update_fields=['estado', 'observacion', 'fecha_actualizacion'])
        raise

    pago.checkout_url = resultado['checkout_url']
    pago.preference_id = resultado.get('preference_id', '') or ''
    pago.save(update_fields=['checkout_url', 'preference_id', 'fecha_actualizacion'])
    return pago


def _auditar_pago(request, *, accion, pago, descripcion, usuario_username):
    registrar_auditoria(
        request,
        accion=accion,
        entidad='Pago',
        entidad_id=pago.pk,
        descripcion=descripcion[:255],
        datos={
            'referencia': pago.referencia,
            'proveedor': pago.proveedor,
            'pasaje_id': pago.pasaje_id,
            'codigo': pago.pasaje.codigo if pago.pasaje_id else '',
            'monto': pago.monto,
            'moneda': pago.moneda,
            'estado_pago': pago.estado,
            'external_id': pago.external_id,
            'metodo': pago.metodo,
        },
        usuario_username=usuario_username,
    )


def registrar_pago_observado(request, pago, descripcion, *, usuario_username='pasarela'):
    """Registra en auditoría un pago que requiere revisión manual."""
    _auditar_pago(
        request,
        accion=AuditLog.ACCION_PAGO_OBSERVADO,
        pago=pago,
        descripcion=descripcion,
        usuario_username=usuario_username,
    )


@transaction.atomic
def procesar_resultado_pago(
    pago_id,
    *,
    estado,
    external_id='',
    metodo='',
    payload=None,
    request=None,
    observacion='',
    usuario_username='pasarela',
):
    """
    Aplica el resultado de la pasarela a un pago de forma idempotente.

    - ``APROBADO`` confirma el pasaje (``VENDIDO``) si la reserva sigue vigente.
    - Si el pasaje ya fue vendido (taquilla/otro pago) o la reserva venció, el
      pago queda ``REEMBOLSO_PENDIENTE`` y se marca el pasaje para revisión.
    - ``RECHAZADO``/``CANCELADO`` no liberan el asiento (la reserva conserva su
      plazo original para reintentar).
    - Repetir el mismo resultado no duplica efectos ni auditoría.

    Devuelve ``(pago, cambio_realizado, evento_auditoria)``.
    """
    estados_validos = {valor for valor, _ in Pago.ESTADOS}
    if estado not in estados_validos:
        raise ValueError(f'Estado de pago inválido: {estado}')

    pago = (
        Pago.objects.select_for_update()
        .select_related('pasaje__salida__ruta__origen', 'pasaje__salida__ruta__destino', 'pasaje__asiento')
        .get(pk=pago_id)
    )
    payload = payload if payload is not None else {}

    # Pago ya aprobado: cualquier notificación posterior es idempotente.
    if pago.estado == Pago.ESTADO_APROBADO:
        return pago, False, ''
    # Reembolso pendiente: no debe revertirse automáticamente.
    if pago.estado == Pago.ESTADO_REEMBOLSO_PENDIENTE:
        return pago, False, ''

    if estado == Pago.ESTADO_PENDIENTE:
        cambios = []
        if external_id and pago.external_id != str(external_id):
            pago.external_id = str(external_id)
            cambios.append('external_id')
        if metodo and pago.metodo != metodo:
            pago.metodo = metodo
            cambios.append('metodo')
        if payload and pago.payload != payload:
            pago.payload = payload
            cambios.append('payload')
        if cambios:
            cambios.append('fecha_actualizacion')
            pago.save(update_fields=cambios)
        return pago, False, ''

    if estado in (Pago.ESTADO_RECHAZADO, Pago.ESTADO_CANCELADO):
        if pago.estado == estado:
            return pago, False, ''
        pago.estado = estado
        if external_id:
            pago.external_id = str(external_id)
        if metodo:
            pago.metodo = metodo
        if payload:
            pago.payload = payload
        pago.observacion = observacion or (
            'Pago rechazado por la pasarela.' if estado == Pago.ESTADO_RECHAZADO else 'Pago cancelado.'
        )
        pago.save()
        descripcion = f'Pago {pago.referencia} {pago.get_estado_display().lower()} para la reserva {pago.pasaje.codigo}'
        _auditar_pago(
            request,
            accion=AuditLog.ACCION_PAGO_RECHAZADO,
            pago=pago,
            descripcion=descripcion,
            usuario_username=usuario_username,
        )
        return pago, True, AuditLog.ACCION_PAGO_RECHAZADO

    # estado == APROBADO
    pasaje = (
        Pasaje.objects.select_for_update()
        .select_related('salida__ruta__origen', 'salida__ruta__destino', 'salida__bus', 'asiento')
        .get(pk=pago.pasaje_id)
    )
    ahora = timezone.now()

    if pasaje.estado == 'RESERVADO' and pasaje.fecha_limite_reserva and pasaje.fecha_limite_reserva <= ahora:
        pasaje.estado = 'ANULADO'
        pasaje.observacion = 'Reserva vencida automáticamente.'
        pasaje.save(update_fields=['estado', 'observacion'])

    if external_id:
        pago.external_id = str(external_id)
    if metodo:
        pago.metodo = metodo
    if payload:
        pago.payload = payload
    pago.fecha_pago = ahora

    if pasaje.estado == 'RESERVADO':
        pasaje.estado = 'VENDIDO'
        pasaje.fecha_limite_reserva = None
        pasaje.save(update_fields=['estado', 'fecha_limite_reserva'])
        pago.estado = Pago.ESTADO_APROBADO
        pago.observacion = observacion or ''
        pago.save()
        descripcion = (
            f'Pago {pago.referencia} aprobado ({pago.proveedor}, {pago.metodo or "n/d"}): '
            f'reserva {pasaje.codigo} confirmada como boleto vendido'
        )
        _auditar_pago(
            request,
            accion=AuditLog.ACCION_PAGO_CONFIRMADO,
            pago=pago,
            descripcion=descripcion,
            usuario_username=usuario_username,
        )
        return pago, True, AuditLog.ACCION_PAGO_CONFIRMADO

    # El cobro llegó cuando el asiento ya no está reservado a nombre del cliente.
    pago.estado = Pago.ESTADO_REEMBOLSO_PENDIENTE
    if pasaje.estado == 'VENDIDO':
        pago.observacion = (
            observacion
            or 'Pago recibido para un pasaje ya vendido (posible pago duplicado o venta en taquilla); requiere reembolso.'
        )
        _append_observacion(
            pasaje,
            f'Pago online recibido para pasaje ya vendido ({pago.referencia}); revisar reembolso.',
        )
    else:
        pago.observacion = observacion or 'Pago recibido para una reserva vencida o anulada; requiere reembolso.'
        _append_observacion(
            pasaje,
            f'Pago online recibido fuera de plazo ({pago.referencia}); revisar reembolso o reagendamiento.',
        )
    pago.save()
    descripcion = (
        f'Pago {pago.referencia} aprobado por la pasarela pero la reserva {pasaje.codigo} '
        f'está {pasaje.get_estado_display().lower()}: requiere reembolso'
    )
    _auditar_pago(
        request,
        accion=AuditLog.ACCION_PAGO_OBSERVADO,
        pago=pago,
        descripcion=descripcion,
        usuario_username=usuario_username,
    )
    return pago, True, AuditLog.ACCION_PAGO_OBSERVADO


def reconciliar_retorno_pago(request, pago):
    """
    Conciliación al volver desde la pasarela.

    Para Mercado Pago consulta el pago directamente en la API (no confía en los
    parámetros de la URL) y aplica el resultado si monto, moneda y referencia
    coinciden. Devuelve el pago actualizado.
    """
    pago.refresh_from_db()
    if pago.estado in ESTADOS_FINALES:
        return pago
    if pago.proveedor != Pago.PROVEEDOR_MERCADOPAGO:
        return pago

    payment_id = (request.GET.get('payment_id') or request.GET.get('collection_id') or '').strip()
    if not payment_id:
        return pago

    try:
        proveedor = obtener_proveedor(Pago.PROVEEDOR_MERCADOPAGO)
        datos = proveedor.consultar_pago(payment_id)
    except PagoOnlineError as exc:
        logger.warning('No se pudo conciliar el pago %s al retornar: %s', pago.referencia, exc)
        return pago

    if datos.get('referencia') != pago.referencia:
        logger.warning('Retorno con referencia distinta para %s: %s', pago.referencia, datos.get('referencia'))
        registrar_pago_observado(
            request,
            pago,
            f'Retorno de pago con referencia externa distinta ({datos.get("referencia") or "vacía"})',
        )
        return pago

    if not coincide_monto(pago, datos):
        pago.observacion = 'El monto o la moneda informados por la pasarela no coinciden con la reserva.'
        pago.save(update_fields=['observacion', 'fecha_actualizacion'])
        registrar_pago_observado(
            request,
            pago,
            f'Retorno de pago con monto/moneda que no coincide ({datos.get("monto")} {datos.get("moneda")})',
        )
        return pago

    pago, _, _ = procesar_resultado_pago(
        pago.pk,
        estado=datos['estado'],
        external_id=datos.get('external_id', payment_id),
        metodo=datos.get('metodo', ''),
        payload=datos.get('payload') or {},
        request=request,
        usuario_username='pasarela',
    )
    return pago
