"""
Vistas públicas de pagos online: inicio de checkout, pasarela simulada,
retorno desde la pasarela y webhook de Mercado Pago.
"""

import json
import logging

from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from auditoria.models import AuditLog
from auditoria.services import registrar_auditoria
from pasajes.models import Pasaje
from pasajes.services import enmascarar_dni, expirar_reserva_si_vencida

from .models import Pago
from .providers import (
    PagoOnlineError,
    nombre_proveedor_configurado,
    obtener_proveedor,
    pagos_online_disponibles,
)
from .services import (
    coincide_monto,
    iniciar_pago_online,
    procesar_resultado_pago,
    reconciliar_retorno_pago,
    registrar_pago_observado,
)

logger = logging.getLogger('apps.pagos')


def _obtener_reserva_web(codigo):
    codigo = (codigo or '').strip().upper()
    return get_object_or_404(
        Pasaje.objects.select_related(
            'salida__ruta__origen',
            'salida__ruta__destino',
            'salida__bus',
            'asiento',
        ),
        codigo=codigo,
        canal='WEB',
    )


def _obtener_pago_web(referencia):
    return get_object_or_404(
        Pago.objects.select_related(
            'pasaje__salida__ruta__origen',
            'pasaje__salida__ruta__destino',
            'pasaje__salida__bus',
            'pasaje__asiento',
        ),
        referencia=referencia,
    )


@require_POST
def iniciar_pago(request, codigo):
    """Crea un intento de pago y redirige al checkout de la pasarela."""
    pasaje = _obtener_reserva_web(codigo)
    expirar_reserva_si_vencida(pasaje)

    if pasaje.estado == 'VENDIDO':
        messages.info(request, 'Esta reserva ya está confirmada como boleto vendido.')
        return redirect('venta_online:detalle_reserva', codigo=pasaje.codigo)
    if pasaje.estado != 'RESERVADO':
        messages.warning(request, 'La reserva ya no está vigente. Vuelve a reservar tu asiento.')
        return redirect('venta_online:detalle_reserva', codigo=pasaje.codigo)
    if not pagos_online_disponibles():
        messages.error(request, 'El pago en línea no está disponible. Puedes pagar en taquilla con tu código.')
        return redirect('venta_online:detalle_reserva', codigo=pasaje.codigo)

    try:
        pago = iniciar_pago_online(request=request, pasaje=pasaje)
    except PagoOnlineError as exc:
        logger.warning('No se pudo iniciar el pago de %s: %s', pasaje.codigo, exc)
        messages.error(request, f'No se pudo iniciar el pago en línea: {exc}')
        return redirect('venta_online:detalle_reserva', codigo=pasaje.codigo)

    registrar_auditoria(
        request,
        accion=AuditLog.ACCION_PAGO_INICIADO,
        entidad='Pago',
        entidad_id=pago.pk,
        descripcion=(
            f'Pago en línea {pago.referencia} iniciado con {pago.proveedor} para la reserva {pasaje.codigo} '
            f'(S/ {pago.monto:.2f})'
        ),
        datos={
            'referencia': pago.referencia,
            'proveedor': pago.proveedor,
            'pasaje_id': pasaje.pk,
            'codigo': pasaje.codigo,
            'monto': pago.monto,
            'moneda': pago.moneda,
            'preference_id': pago.preference_id,
        },
        usuario_username='venta-web',
    )
    return redirect(pago.checkout_url)


@require_http_methods(['GET', 'POST'])
def simulado_checkout(request, referencia):
    """Pasarela simulada local (solo disponible con PAGOS_PROVIDER=simulado)."""
    if nombre_proveedor_configurado() != Pago.PROVEEDOR_SIMULADO:
        raise Http404('Pasarela simulada no disponible.')
    pago = _obtener_pago_web(referencia)
    if pago.proveedor != Pago.PROVEEDOR_SIMULADO:
        raise Http404('Pago no corresponde a la pasarela simulada.')
    pasaje = pago.pasaje

    if request.method == 'POST':
        if pago.estado != Pago.ESTADO_PENDIENTE:
            messages.info(request, 'Este pago ya fue procesado.')
            return redirect('venta_online:detalle_reserva', codigo=pasaje.codigo)

        accion = request.POST.get('accion', '')
        if accion not in ('aprobar', 'rechazar'):
            messages.error(request, 'Acción de pago inválida.')
            return redirect('pagos:simulado_checkout', referencia=pago.referencia)

        if accion == 'aprobar':
            estado = Pago.ESTADO_APROBADO
            external_id = f'SIM-{pago.referencia[-12:]}'
        else:
            estado = Pago.ESTADO_RECHAZADO
            external_id = ''

        pago, _, _ = procesar_resultado_pago(
            pago.pk,
            estado=estado,
            external_id=external_id,
            metodo='simulado',
            payload={'simulado': True, 'accion': accion},
            request=request,
            usuario_username='venta-web',
        )
        pago.refresh_from_db()

        if pago.estado == Pago.ESTADO_APROBADO:
            messages.success(
                request,
                '¡Pago aprobado! Tu boleto quedó confirmado. Preséntalo al abordar junto con tu DNI.',
            )
        elif pago.estado == Pago.ESTADO_REEMBOLSO_PENDIENTE:
            messages.warning(
                request,
                'Recibimos tu pago, pero la reserva ya no estaba vigente. '
                'Acércate a la agencia para coordinar el reembolso o reagendamiento.',
            )
        else:
            messages.error(
                request,
                'El pago fue rechazado. Puedes intentarlo nuevamente o pagar en taquilla con tu código.',
            )
        return redirect('venta_online:detalle_reserva', codigo=pasaje.codigo)

    expirar_reserva_si_vencida(pasaje)
    if pago.estado != Pago.ESTADO_PENDIENTE:
        messages.info(request, 'Este pago ya fue procesado.')
        return redirect('venta_online:detalle_reserva', codigo=pasaje.codigo)
    if pasaje.estado != 'RESERVADO':
        messages.warning(request, 'La reserva ya no está vigente. Vuelve a reservar tu asiento.')
        return redirect('venta_online:detalle_reserva', codigo=pasaje.codigo)

    segundos = 0
    if pasaje.fecha_limite_reserva:
        segundos = max(0, int((pasaje.fecha_limite_reserva - timezone.now()).total_seconds()))

    return render(
        request,
        'pagos/simulado_checkout.html',
        {
            'pago': pago,
            'pasaje': pasaje,
            'dni_mask': enmascarar_dni(pasaje.pasajero_dni),
            'segundos_restantes': segundos,
        },
    )


def retorno_pago(request):
    """URL de retorno del cliente desde la pasarela (conciliación segura)."""
    referencia = (request.GET.get('ref') or request.GET.get('external_reference') or '').strip()
    if not referencia:
        messages.info(request, 'No encontramos la referencia del pago.')
        return redirect('venta_online:consulta')

    pago = Pago.objects.select_related('pasaje').filter(referencia=referencia).first()
    if pago is None:
        messages.info(request, 'No encontramos la referencia del pago.')
        return redirect('venta_online:consulta')

    pago = reconciliar_retorno_pago(request, pago)
    pago.refresh_from_db()
    codigo = pago.pasaje.codigo
    if not codigo:  # pragma: no cover - los pagos online siempre tienen reserva web
        return redirect('venta_online:consulta')

    if pago.estado == Pago.ESTADO_APROBADO:
        messages.success(request, '¡Pago confirmado! Tu boleto está listo para abordar.')
    elif pago.estado == Pago.ESTADO_RECHAZADO:
        messages.error(request, 'El pago no fue aprobado. Puedes intentarlo nuevamente o pagar en taquilla.')
    elif pago.estado == Pago.ESTADO_CANCELADO:
        messages.warning(request, 'El pago fue cancelado. Puedes intentarlo nuevamente o pagar en taquilla.')
    elif pago.estado == Pago.ESTADO_REEMBOLSO_PENDIENTE:
        messages.warning(
            request,
            'Recibimos tu pago, pero la reserva ya no estaba vigente. Acércate a la agencia para coordinar el reembolso.',
        )
    else:
        messages.info(request, 'El pago está pendiente de confirmación. Te avisaremos cuando se acredite.')
    return redirect('venta_online:detalle_reserva', codigo=codigo)


def _tipo_notificacion_mercadopago(request):
    tipo = request.GET.get('type') or request.GET.get('topic') or ''
    if not tipo:
        try:
            body = json.loads(request.body.decode('utf-8') or '{}')
        except (ValueError, UnicodeDecodeError):
            body = {}
        if isinstance(body, dict):
            tipo = body.get('type') or body.get('topic') or ''
    return str(tipo).strip().lower()


@csrf_exempt
@require_POST
def webhook(request):
    """
    Webhook de Mercado Pago.

    - CSRF exento (lo invoca la pasarela), pero exige firma HMAC válida.
    - Ignora notificaciones que no sean de pagos.
    - Siempre consulta el pago en la API antes de confiar en el estado.
    - Verifica referencia, monto y moneda; es idempotente.
    """
    if nombre_proveedor_configurado() != Pago.PROVEEDOR_MERCADOPAGO:
        return HttpResponse(status=404)

    tipo = _tipo_notificacion_mercadopago(request)
    if tipo and tipo not in ('payment', 'payment.created', 'payment.updated'):
        return HttpResponse('ignored', status=200, content_type='text/plain')

    try:
        proveedor = obtener_proveedor(Pago.PROVEEDOR_MERCADOPAGO)
    except PagoOnlineError as exc:
        logger.error('Webhook recibido con Mercado Pago mal configurado: %s', exc)
        return HttpResponse(status=503)

    external_id = proveedor.validar_webhook(request)
    if not external_id:
        logger.warning('Webhook de Mercado Pago rechazado: firma inválida o ausente.')
        return HttpResponse(status=401)

    try:
        datos = proveedor.consultar_pago(external_id)
    except PagoOnlineError as exc:
        logger.warning('No se pudo consultar el pago %s en Mercado Pago: %s', external_id, exc)
        return HttpResponse(status=502)

    referencia = datos.get('referencia') or ''
    pago = Pago.objects.select_related('pasaje').filter(referencia=referencia).first()
    if pago is None or pago.proveedor != Pago.PROVEEDOR_MERCADOPAGO:
        logger.warning('Webhook de Mercado Pago con referencia desconocida: %s', referencia)
        return HttpResponse('ignored', status=200, content_type='text/plain')

    if not coincide_monto(pago, datos):
        logger.warning(
            'Webhook de Mercado Pago con monto/moneda distinto para %s: %s %s (esperado %s %s)',
            pago.referencia,
            datos.get('monto'),
            datos.get('moneda'),
            pago.monto,
            pago.moneda,
        )
        registrar_pago_observado(
            request,
            pago,
            f'Webhook con monto/moneda que no coincide ({datos.get("monto")} {datos.get("moneda")})',
        )
        return HttpResponse('amount_mismatch', status=200, content_type='text/plain')

    procesar_resultado_pago(
        pago.pk,
        estado=datos.get('estado', Pago.ESTADO_PENDIENTE),
        external_id=datos.get('external_id', external_id),
        metodo=datos.get('metodo', ''),
        payload=datos.get('payload') or {},
        request=request,
        usuario_username='pasarela',
    )
    return HttpResponse('ok', status=200, content_type='text/plain')
