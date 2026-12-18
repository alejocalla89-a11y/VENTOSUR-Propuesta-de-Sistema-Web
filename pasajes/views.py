from datetime import timedelta

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from auditoria.models import AuditLog
from auditoria.services import registrar_auditoria
from flota.models import Asiento, Salida
from pagos.models import Pago
from usuarios.decorators import rol_requerido

from .models import Pasaje
from .services import (
    ESTADOS_SALIDA_ABORDAJE,
    PATRON_DNI,
    AbordajeError,
    enmascarar_dni,
    evaluar_abordaje,
    expirar_reserva_si_vencida,
    expirar_reservas_vencidas,
    extraer_codigo_reserva,
    registrar_abordaje,
    revertir_abordaje,
)


def _liberar_reservas_vencidas():
    """Libera automáticamente reservas cuyo tiempo límite ya expiró."""
    return expirar_reservas_vencidas()


def _cancelar_pagos_pendientes(pasaje, motivo):
    """Cancela intentos de pago en línea aún pendientes (si la reserva se cierra en taquilla)."""
    Pago.objects.filter(pasaje=pasaje, estado=Pago.ESTADO_PENDIENTE).update(
        estado=Pago.ESTADO_CANCELADO,
        observacion=motivo,
    )


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def lista_salidas_pasajes(request):
    _liberar_reservas_vencidas()
    salidas = (
        Salida.objects.filter(estado='PROGRAMADA', activo=True)
        .select_related('ruta__origen', 'ruta__destino', 'bus', 'conductor')
        .order_by('fecha_hora_salida')
    )

    datos_salidas = []
    for s in salidas:
        ocupados = s.pasajes.filter(estado__in=['VENDIDO', 'RESERVADO']).count()
        total = s.bus.total_asientos
        datos_salidas.append(
            {
                'salida': s,
                'ocupados': ocupados,
                'disponibles': total - ocupados,
                'total': total,
            }
        )

    return render(request, 'pasajes/salidas.html', {'datos_salidas': datos_salidas})


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def croquis_salida(request, salida_id):
    _liberar_reservas_vencidas()
    salida = get_object_or_404(
        Salida.objects.select_related('ruta__origen', 'ruta__destino', 'bus', 'conductor'), id=salida_id, activo=True
    )

    if request.method == 'POST':
        asiento_id = request.POST.get('asiento_id')
        dni = request.POST.get('pasajero_dni', '').strip()
        nombre = request.POST.get('pasajero_nombre', '').strip()
        telefono = request.POST.get('pasajero_telefono', '').strip()
        accion = request.POST.get('accion', 'VENDIDO')  # VENDIDO o RESERVADO

        if not (asiento_id and dni and nombre):
            messages.error(request, 'Debes seleccionar un asiento y completar DNI y nombre del pasajero.')
            return redirect('pasajes:croquis_salida', salida_id=salida.id)

        asiento = get_object_or_404(Asiento, id=asiento_id, bus=salida.bus)

        try:
            with transaction.atomic():
                pasaje = Pasaje.objects.create(
                    salida=salida,
                    asiento=asiento,
                    pasajero_dni=dni,
                    pasajero_nombre=nombre,
                    pasajero_telefono=telefono,
                    precio=salida.ruta.precio_pasaje,
                    estado=accion,
                    vendedor=request.user,
                )
            texto = 'vendido' if accion == 'VENDIDO' else 'reservado (30 min)'
            es_venta = accion == 'VENDIDO'
            registrar_auditoria(
                request,
                accion=AuditLog.ACCION_VENTA_PASAJE if es_venta else AuditLog.ACCION_RESERVA_PASAJE,
                entidad='Pasaje',
                entidad_id=pasaje.pk,
                descripcion=(
                    f'Asiento {asiento.numero} de la salida "{salida}" '
                    f'{"vendido" if es_venta else "reservado"} para {nombre} (DNI {dni})'
                ),
                datos={
                    'salida_id': salida.pk,
                    'salida': str(salida),
                    'asiento_numero': asiento.numero,
                    'pasajero_nombre': nombre,
                    'pasajero_dni': dni,
                    'precio': salida.ruta.precio_pasaje,
                    'estado': accion,
                },
            )
            messages.success(request, f'Asiento {asiento.numero} {texto} correctamente para {nombre}.')
        except IntegrityError:
            messages.error(
                request, f'El asiento {asiento.numero} ya fue ocupado por otro usuario. El croquis se ha actualizado.'
            )

        return redirect('pasajes:croquis_salida', salida_id=salida.id)

    # Construir matriz de filas para el croquis
    pasajes_activos = {p.asiento_id: p for p in salida.pasajes.filter(estado__in=['VENDIDO', 'RESERVADO'])}
    asientos = salida.bus.asientos.all().order_by('fila', 'columna')
    filas = {}
    for a in asientos:
        pasaje = pasajes_activos.get(a.id)
        estado = pasaje.estado if pasaje else 'LIBRE'
        filas.setdefault(a.fila, []).append(
            {
                'asiento': a,
                'estado': estado,
                'pasaje': pasaje,
            }
        )

    return render(
        request,
        'pasajes/croquis.html',
        {
            'salida': salida,
            'filas': filas,
        },
    )


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def lista_pasajes(request):
    _liberar_reservas_vencidas()
    canal = request.GET.get('canal', '').strip()
    pasajes = Pasaje.objects.select_related(
        'salida__ruta__origen', 'salida__ruta__destino', 'asiento', 'vendedor'
    ).prefetch_related('pagos')
    if canal in ('TAQUILLA', 'WEB'):
        pasajes = pasajes.filter(canal=canal)
    pasajes = pasajes[:100]
    return render(
        request,
        'pasajes/lista_pasajes.html',
        {
            'pasajes': pasajes,
            'canal_actual': canal,
        },
    )


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def confirmar_reserva(request, pasaje_id):
    _liberar_reservas_vencidas()
    pasaje = get_object_or_404(Pasaje, id=pasaje_id, estado='RESERVADO')
    pasaje.estado = 'VENDIDO'
    pasaje.fecha_limite_reserva = None
    pasaje.save()
    _cancelar_pagos_pendientes(pasaje, 'Reserva confirmada en taquilla.')
    registrar_auditoria(
        request,
        accion=AuditLog.ACCION_CONFIRMAR_RESERVA,
        entidad='Pasaje',
        entidad_id=pasaje.pk,
        descripcion=f'Reserva del boleto #{pasaje.pk} confirmada como vendida ({pasaje.pasajero_nombre})',
        datos={
            'salida_id': pasaje.salida_id,
            'asiento_numero': pasaje.asiento.numero,
            'pasajero_nombre': pasaje.pasajero_nombre,
            'pasajero_dni': pasaje.pasajero_dni,
            'precio': pasaje.precio,
            'canal': pasaje.canal,
            'codigo': pasaje.codigo,
        },
    )
    messages.success(request, f'Reserva del boleto #{pasaje.id} confirmada como VENDIDA.')
    return redirect('pasajes:lista_pasajes')


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def anular_pasaje(request, pasaje_id):
    _liberar_reservas_vencidas()
    pasaje = get_object_or_404(Pasaje, id=pasaje_id)
    if not pasaje.puede_anular_o_postergar:
        messages.error(
            request, 'No se puede anular: faltan menos de 2 horas para la salida o el pasaje ya no está activo.'
        )
        return redirect('pasajes:lista_pasajes')

    pasaje.estado = 'ANULADO'
    pasaje.observacion = f'Anulado por {request.user.username}'
    pasaje.save()
    _cancelar_pagos_pendientes(pasaje, 'Reserva anulada en taquilla.')
    registrar_auditoria(
        request,
        accion=AuditLog.ACCION_ANULAR_PASAJE,
        entidad='Pasaje',
        entidad_id=pasaje.pk,
        descripcion=f'Boleto #{pasaje.pk} anulado ({pasaje.pasajero_nombre}, asiento {pasaje.asiento.numero})',
        datos={
            'salida_id': pasaje.salida_id,
            'asiento_numero': pasaje.asiento.numero,
            'pasajero_nombre': pasaje.pasajero_nombre,
            'pasajero_dni': pasaje.pasajero_dni,
            'precio': pasaje.precio,
            'estado_nuevo': 'ANULADO',
        },
    )
    messages.warning(request, f'Boleto #{pasaje.id} anulado. El asiento {pasaje.asiento.numero} ha quedado libre.')
    return redirect('pasajes:lista_pasajes')


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def postergar_pasaje(request, pasaje_id):
    _liberar_reservas_vencidas()
    pasaje = get_object_or_404(Pasaje, id=pasaje_id)
    if not pasaje.puede_anular_o_postergar:
        messages.error(
            request, 'No se puede postergar: faltan menos de 2 horas para la salida o el pasaje no está activo.'
        )
        return redirect('pasajes:lista_pasajes')

    salidas_disponibles = (
        Salida.objects.filter(ruta=pasaje.salida.ruta, estado='PROGRAMADA', activo=True)
        .exclude(id=pasaje.salida_id)
        .order_by('fecha_hora_salida')
    )

    if request.method == 'POST':
        nueva_salida_id = request.POST.get('nueva_salida_id')
        nueva_salida = get_object_or_404(Salida, id=nueva_salida_id, estado='PROGRAMADA', activo=True)

        ocupados_ids = nueva_salida.pasajes.filter(estado__in=['VENDIDO', 'RESERVADO']).values_list(
            'asiento_id', flat=True
        )
        asiento_libre = nueva_salida.bus.asientos.exclude(id__in=ocupados_ids).first()

        if not asiento_libre:
            messages.error(request, 'La salida seleccionada no tiene asientos disponibles.')
            return redirect('pasajes:postergar_pasaje', pasaje_id=pasaje.id)

        with transaction.atomic():
            pasaje.estado = 'POSTERGADO'
            pasaje.observacion = f'Postergado a salida #{nueva_salida.id}'
            pasaje.save()

            nuevo_pasaje = Pasaje.objects.create(
                salida=nueva_salida,
                asiento=asiento_libre,
                pasajero_dni=pasaje.pasajero_dni,
                pasajero_nombre=pasaje.pasajero_nombre,
                pasajero_telefono=pasaje.pasajero_telefono,
                precio=pasaje.precio,
                estado='VENDIDO',
                vendedor=request.user,
                pasaje_anterior=pasaje,
                observacion=f'Reprogramado desde boleto #{pasaje.id}',
            )

        registrar_auditoria(
            request,
            accion=AuditLog.ACCION_POSTERGAR_PASAJE,
            entidad='Pasaje',
            entidad_id=pasaje.pk,
            descripcion=(
                f'Boleto #{pasaje.pk} postergado a la salida "{nueva_salida}" '
                f'(nuevo boleto #{nuevo_pasaje.pk}, asiento {asiento_libre.numero})'
            ),
            datos={
                'pasaje_anterior_id': pasaje.pk,
                'pasaje_nuevo_id': nuevo_pasaje.pk,
                'salida_anterior_id': pasaje.salida_id,
                'salida_nueva_id': nueva_salida.pk,
                'salida_nueva': str(nueva_salida),
                'asiento_nuevo_numero': asiento_libre.numero,
                'pasajero_nombre': pasaje.pasajero_nombre,
                'pasajero_dni': pasaje.pasajero_dni,
            },
        )

        messages.success(request, f'Pasaje postergado correctamente. Nuevo asiento asignado: {asiento_libre.numero}.')
        return redirect('pasajes:lista_pasajes')

    return render(
        request,
        'pasajes/postergar.html',
        {
            'pasaje': pasaje,
            'salidas_disponibles': salidas_disponibles,
        },
    )


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def manifiesto_pasajeros(request, salida_id):
    salida = get_object_or_404(
        Salida.objects.select_related('ruta__origen', 'ruta__destino', 'bus', 'conductor'), id=salida_id
    )
    pasajes = list(salida.pasajes.filter(estado='VENDIDO').select_related('asiento').order_by('asiento__numero'))
    return render(
        request,
        'pasajes/manifiesto.html',
        {
            'salida': salida,
            'pasajes': pasajes,
            'total_abordados': sum(1 for p in pasajes if p.fecha_abordaje),
        },
    )


# =============================================================================
# Verificación de boletos y registro de abordaje (staff)
# =============================================================================


def _pasaje_para_abordaje(pasaje_id):
    return get_object_or_404(
        Pasaje.objects.select_related(
            'salida__ruta__origen',
            'salida__ruta__destino',
            'salida__bus',
            'asiento',
            'abordado_por',
            'vendedor',
        ).prefetch_related('pagos'),
        id=pasaje_id,
    )


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def abordaje_salidas(request):
    """Panel de abordaje: buscar boleto por código/DNI y ver salidas próximas."""
    _liberar_reservas_vencidas()
    q = request.GET.get('q', '').strip()
    resultados_dni = []

    if q:
        codigo = extraer_codigo_reserva(q)
        if codigo:
            pasaje = Pasaje.objects.filter(codigo=codigo).only('id').first()
            if pasaje:
                return redirect('pasajes:abordaje_pasaje', pasaje_id=pasaje.id)
            messages.error(request, f'No encontramos ningún boleto con el código {codigo}.')
        elif PATRON_DNI.match(q):
            resultados_dni = list(
                Pasaje.objects.filter(pasajero_dni=q, estado__in=['VENDIDO', 'RESERVADO'])
                .select_related('salida__ruta__origen', 'salida__ruta__destino', 'salida__bus', 'asiento')
                .order_by('salida__fecha_hora_salida')
            )
            if len(resultados_dni) == 1:
                return redirect('pasajes:abordaje_pasaje', pasaje_id=resultados_dni[0].id)
            if resultados_dni:
                messages.info(
                    request,
                    f'Se encontraron {len(resultados_dni)} boletos para el DNI {q}. Selecciona el correcto.',
                )
            else:
                messages.error(request, f'No hay boletos activos para el DNI {q}.')
        else:
            messages.error(
                request,
                'Ingresa un código VS-XXXXXXXX (o pega la URL del QR) o un DNI de 8 dígitos.',
            )

    desde = timezone.now() - timedelta(hours=6)
    salidas = list(
        Salida.objects.filter(
            activo=True,
            estado__in=ESTADOS_SALIDA_ABORDAJE,
            fecha_hora_salida__gte=desde,
        )
        .select_related('ruta__origen', 'ruta__destino', 'bus', 'conductor')
        .annotate(
            total_vendidos=Count('pasajes', filter=Q(pasajes__estado='VENDIDO'), distinct=True),
            total_abordados=Count(
                'pasajes',
                filter=Q(pasajes__estado='VENDIDO', pasajes__fecha_abordaje__isnull=False),
                distinct=True,
            ),
            total_reservados=Count('pasajes', filter=Q(pasajes__estado='RESERVADO'), distinct=True),
        )
        .order_by('fecha_hora_salida')[:25]
    )
    for salida in salidas:
        salida.pendientes_abordaje = max(0, salida.total_vendidos - salida.total_abordados)

    return render(
        request,
        'pasajes/abordaje_salidas.html',
        {
            'q': q,
            'resultados_dni': resultados_dni,
            'salidas': salidas,
        },
    )


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def abordaje_pasaje(request, pasaje_id):
    """Verificación de un boleto y registro/reversión de su abordaje."""
    pasaje = _pasaje_para_abordaje(pasaje_id)
    expirar_reserva_si_vencida(pasaje)
    puede_revertir = bool(request.user.is_superuser or request.user.rol in ('ADMIN', 'JEFE'))

    if request.method == 'POST':
        accion = request.POST.get('accion')
        if accion == 'abordar':
            try:
                pasaje = registrar_abordaje(pasaje.id, request.user)
            except AbordajeError as exc:
                messages.error(request, str(exc))
            else:
                codigo_txt = f' ({pasaje.codigo})' if pasaje.codigo else ''
                registrar_auditoria(
                    request,
                    accion=AuditLog.ACCION_ABORDAJE,
                    entidad='Pasaje',
                    entidad_id=pasaje.pk,
                    descripcion=(
                        f'Abordaje registrado: boleto #{pasaje.pk}{codigo_txt}, '
                        f'{pasaje.pasajero_nombre}, asiento {pasaje.asiento.numero}, '
                        f'salida "{pasaje.salida}"'
                    ),
                    datos={
                        'pasaje_id': pasaje.pk,
                        'codigo': pasaje.codigo,
                        'salida_id': pasaje.salida_id,
                        'salida': str(pasaje.salida),
                        'asiento_numero': pasaje.asiento.numero,
                        'pasajero_nombre': pasaje.pasajero_nombre,
                        'pasajero_dni': pasaje.pasajero_dni,
                        'canal': pasaje.canal,
                        'fecha_abordaje': pasaje.fecha_abordaje,
                    },
                )
                messages.success(
                    request,
                    f'Abordaje registrado para {pasaje.pasajero_nombre} (asiento {pasaje.asiento.numero}).',
                )
        elif accion == 'revertir':
            if not puede_revertir:
                messages.error(request, 'Solo ADMIN o JEFE pueden revertir un abordaje.')
            else:
                fecha_anterior = pasaje.fecha_abordaje
                usuario_anterior = pasaje.abordado_por.username if pasaje.abordado_por else ''
                try:
                    pasaje = revertir_abordaje(pasaje.id)
                except AbordajeError as exc:
                    messages.error(request, str(exc))
                else:
                    pasaje = _pasaje_para_abordaje(pasaje.id)
                    codigo_txt = f' ({pasaje.codigo})' if pasaje.codigo else ''
                    registrar_auditoria(
                        request,
                        accion=AuditLog.ACCION_REVERTIR_ABORDAJE,
                        entidad='Pasaje',
                        entidad_id=pasaje.pk,
                        descripcion=(
                            f'Abordaje revertido: boleto #{pasaje.pk}{codigo_txt}, '
                            f'{pasaje.pasajero_nombre}, asiento {pasaje.asiento.numero}'
                        ),
                        datos={
                            'pasaje_id': pasaje.pk,
                            'codigo': pasaje.codigo,
                            'salida_id': pasaje.salida_id,
                            'asiento_numero': pasaje.asiento.numero,
                            'pasajero_nombre': pasaje.pasajero_nombre,
                            'fecha_abordaje_anterior': fecha_anterior,
                            'abordado_por_anterior': usuario_anterior,
                        },
                    )
                    messages.warning(
                        request,
                        f'Abordaje revertido para {pasaje.pasajero_nombre}. El boleto vuelve a estar pendiente de abordaje.',
                    )
        else:
            messages.error(request, 'Acción de abordaje no válida.')
        return redirect('pasajes:abordaje_pasaje', pasaje_id=pasaje_id)

    puede_abordar, motivo = evaluar_abordaje(pasaje)
    return render(
        request,
        'pasajes/abordaje_pasaje.html',
        {
            'pasaje': pasaje,
            'puede_abordar': puede_abordar,
            'motivo_no_abordaje': motivo,
            'puede_revertir': puede_revertir and bool(pasaje.fecha_abordaje),
            'ultimo_pago': pasaje.ultimo_pago,
            'pago_aprobado': pasaje.pago_aprobado,
            'dni_mask': enmascarar_dni(pasaje.pasajero_dni),
        },
    )
