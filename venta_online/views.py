"""
Vistas públicas de venta online: búsqueda de salidas, croquis de asientos,
reserva con expiración, confirmación con código/QR y consulta de reserva.
"""

from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from auditoria.models import AuditLog
from auditoria.services import registrar_auditoria
from flota.models import Asiento, Ruta, Salida
from pasajes.models import Pasaje
from pasajes.services import (
    crear_reserva_web,
    enmascarar_dni,
    enmascarar_email,
    enmascarar_telefono,
    expirar_reserva_si_vencida,
    expirar_reservas_vencidas,
)

from .forms import BusquedaSalidaForm, ConsultaReservaForm, DatosPasajeroForm
from .pdf import generar_pdf_boleto
from .qr import generar_qr_svg
from .throttling import reserva_bloqueada

ESTADOS_ACTIVOS = ('VENDIDO', 'RESERVADO')
ROLES_ABORDAJE = ('ADMIN', 'JEFE', 'BOLETERO')


def _puede_verificar_abordaje(user):
    return bool(user.is_authenticated and (user.is_superuser or user.rol in ROLES_ABORDAJE))


def _minutos_antelacion():
    return getattr(settings, 'VENTA_ONLINE_MINUTOS_ANTELACION', 30)


def _minutos_reserva():
    return getattr(settings, 'RESERVA_PASAJE_MINUTOS', 30)


def _salidas_publicas():
    """Salidas programadas, activas y futuras que pueden venderse en línea."""
    limite = timezone.now() + timedelta(minutes=_minutos_antelacion())
    return (
        Salida.objects.filter(
            estado='PROGRAMADA',
            activo=True,
            ruta__activo=True,
            fecha_hora_salida__gt=limite,
        )
        .select_related('ruta__origen', 'ruta__destino', 'bus', 'conductor')
        .order_by('fecha_hora_salida')
    )


def _ocupacion_por_salida(salidas):
    """Mapa ``salida_id -> set(asiento_id)`` con pasajes activos."""
    ids = [s.id for s in salidas]
    ocupados = {}
    if not ids:
        return ocupados
    filas = Pasaje.objects.filter(
        salida_id__in=ids,
        estado__in=ESTADOS_ACTIVOS,
    ).values_list('salida_id', 'asiento_id')
    for salida_id, asiento_id in filas:
        ocupados.setdefault(salida_id, set()).add(asiento_id)
    return ocupados


def _datos_salida(salida, ocupados):
    total = salida.bus.total_asientos
    ocupados_set = ocupados.get(salida.id, set())
    return {
        'salida': salida,
        'total': total,
        'ocupados': len(ocupados_set),
        'disponibles': max(0, total - len(ocupados_set)),
    }


def _listar_salidas(origen=None, destino=None, fecha=None, limite=50):
    expirar_reservas_vencidas()
    qs = _salidas_publicas()
    if origen is not None:
        qs = qs.filter(ruta__origen=origen)
    if destino is not None:
        qs = qs.filter(ruta__destino=destino)
    if fecha is not None:
        qs = qs.filter(fecha_hora_salida__date=fecha)

    candidatas = list(qs[:200])
    ocupados = _ocupacion_por_salida(candidatas)
    datos = []
    for salida in candidatas:
        info = _datos_salida(salida, ocupados)
        if info['disponibles'] > 0:
            datos.append(info)
            if len(datos) >= limite:
                break
    return datos


def _asiento_ocupado(salida, asiento):
    return Pasaje.objects.filter(
        salida=salida,
        asiento=asiento,
        estado__in=ESTADOS_ACTIVOS,
    ).exists()


def _obtener_reserva(codigo):
    codigo = (codigo or '').strip().upper()
    return get_object_or_404(
        Pasaje.objects.select_related(
            'salida__ruta__origen',
            'salida__ruta__destino',
            'salida__bus',
            'asiento',
        ).prefetch_related('pagos'),
        codigo=codigo,
        canal='WEB',
    )


def _qr_de_reserva(request, pasaje):
    if pasaje.estado not in ESTADOS_ACTIVOS:
        return ''
    url = request.build_absolute_uri(reverse('venta_online:detalle_reserva', args=[pasaje.codigo]))
    return generar_qr_svg(url)


# =============================================================================
# Vistas públicas
# =============================================================================


def inicio(request):
    """Landing pública con buscador, rutas activas y próximas salidas."""
    limite = timezone.now() + timedelta(minutes=_minutos_antelacion())
    rutas = (
        Ruta.objects.filter(
            activo=True,
            origen__activo=True,
            destino__activo=True,
            salidas__estado='PROGRAMADA',
            salidas__activo=True,
            salidas__fecha_hora_salida__gt=limite,
        )
        .select_related('origen', 'destino')
        .distinct()
        .order_by('origen__ciudad', 'destino__ciudad')
    )
    return render(
        request,
        'venta_online/inicio.html',
        {
            'form': BusquedaSalidaForm(),
            'datos_salidas': _listar_salidas(limite=6),
            'rutas': rutas[:12],
        },
    )


def resultados(request):
    """Resultados de búsqueda de salidas con asientos disponibles."""
    datos = []
    if request.GET:
        form = BusquedaSalidaForm(request.GET)
        if form.is_valid():
            cleaned = form.cleaned_data
            datos = _listar_salidas(
                origen=cleaned.get('origen'),
                destino=cleaned.get('destino'),
                fecha=cleaned.get('fecha'),
                limite=50,
            )
    else:
        form = BusquedaSalidaForm()
        datos = _listar_salidas(limite=50)

    return render(
        request,
        'venta_online/resultados.html',
        {
            'form': form,
            'datos_salidas': datos,
        },
    )


def _obtener_salida_publica_o_redirigir(request, salida_id):
    """
    Devuelve ``(salida, None)`` si está habilitada para venta en línea.
    Si existe pero ya no está disponible, registra un aviso y devuelve ``(None, redirect)``.
    Si el ID no existe, lanza ``Http404``.
    """
    salida = _salidas_publicas().filter(pk=salida_id).first()
    if salida is not None:
        return salida, None

    existente = Salida.objects.select_related('ruta').filter(pk=salida_id).first()
    if existente is None:
        raise Http404('Salida no encontrada.')

    if existente.estado == 'CANCELADA':
        aviso = 'Esta salida fue cancelada. Te mostramos las próximas salidas disponibles.'
    elif existente.estado != 'PROGRAMADA' or existente.fecha_hora_salida <= timezone.now():
        aviso = 'Esta salida ya partió o finalizó. Te mostramos las próximas salidas disponibles.'
    elif not existente.activo or not existente.ruta.activo:
        aviso = 'Esta salida ya no está disponible para venta en línea. Elige otro horario.'
    else:
        aviso = (
            f'La venta en línea para esta salida ya cerró (cierra {_minutos_antelacion()} min antes). '
            'Te mostramos las próximas salidas disponibles.'
        )
    messages.warning(request, aviso)
    return None, redirect('venta_online:salidas')


def detalle_salida(request, salida_id):
    """Croquis público de asientos de una salida."""
    salida, respuesta = _obtener_salida_publica_o_redirigir(request, salida_id)
    if respuesta is not None:
        return respuesta
    expirar_reservas_vencidas(salida)

    activos = {
        p.asiento_id: p.estado
        for p in Pasaje.objects.filter(salida=salida, estado__in=ESTADOS_ACTIVOS).only('asiento_id', 'estado')
    }
    asientos = list(salida.bus.asientos.all().order_by('fila', 'columna'))
    mitad = (salida.bus.columnas + 1) // 2

    def _item(asiento):
        return {
            'asiento': asiento,
            'estado': activos.get(asiento.id, 'LIBRE'),
        }

    filas = []
    for numero_fila in sorted({a.fila for a in asientos}):
        de_fila = [a for a in asientos if a.fila == numero_fila]
        filas.append(
            {
                'numero': numero_fila,
                'izquierda': [_item(a) for a in de_fila if a.columna <= mitad],
                'derecha': [_item(a) for a in de_fila if a.columna > mitad],
            }
        )

    disponibles = sum(1 for a in asientos if a.id not in activos)
    return render(
        request,
        'venta_online/detalle_salida.html',
        {
            'salida': salida,
            'filas': filas,
            'total_asientos': len(asientos),
            'disponibles': disponibles,
            'precio': salida.ruta.precio_pasaje,
            'minutos_reserva': _minutos_reserva(),
        },
    )


def reservar(request, salida_id):
    """Formulario de datos del pasajero y creación de la reserva web."""
    salida, respuesta = _obtener_salida_publica_o_redirigir(request, salida_id)
    if respuesta is not None:
        return respuesta

    asiento_id = request.POST.get('asiento_id') or request.GET.get('asiento')
    if not asiento_id:
        messages.error(request, 'Selecciona un asiento para continuar.')
        return redirect('venta_online:detalle_salida', salida_id=salida.id)

    asiento = get_object_or_404(Asiento, pk=asiento_id, bus_id=salida.bus_id)
    expirar_reservas_vencidas(salida)

    if _asiento_ocupado(salida, asiento):
        messages.error(request, f'El asiento {asiento.numero} ya está ocupado. Elige otro asiento.')
        return redirect('venta_online:detalle_salida', salida_id=salida.id)

    if request.method == 'POST':
        if reserva_bloqueada(request):
            return render(request, 'venta_online/bloqueado.html', status=429)

        form = DatosPasajeroForm(request.POST)
        if form.is_valid():
            datos = form.cleaned_data
            try:
                with transaction.atomic():
                    if _asiento_ocupado(salida, asiento):
                        messages.error(
                            request,
                            f'El asiento {asiento.numero} acaba de ser ocupado por otro pasajero. Elige otro asiento.',
                        )
                        return redirect('venta_online:detalle_salida', salida_id=salida.id)
                    pasaje = crear_reserva_web(
                        salida=salida,
                        asiento=asiento,
                        nombre=datos['pasajero_nombre'],
                        dni=datos['pasajero_dni'],
                        telefono=datos.get('pasajero_telefono', ''),
                        email=datos.get('pasajero_email', ''),
                    )
            except IntegrityError:
                messages.error(
                    request,
                    f'El asiento {asiento.numero} acaba de ser ocupado por otro pasajero. Elige otro asiento.',
                )
                return redirect('venta_online:detalle_salida', salida_id=salida.id)

            registrar_auditoria(
                request,
                accion=AuditLog.ACCION_RESERVA_WEB,
                entidad='Pasaje',
                entidad_id=pasaje.pk,
                descripcion=(
                    f'Reserva web {pasaje.codigo}: asiento {asiento.numero} de la salida '
                    f'"{salida}" para {pasaje.pasajero_nombre}'
                ),
                datos={
                    'codigo': pasaje.codigo,
                    'canal': pasaje.canal,
                    'salida_id': salida.pk,
                    'salida': str(salida),
                    'asiento_numero': asiento.numero,
                    'pasajero_nombre': pasaje.pasajero_nombre,
                    'pasajero_dni': pasaje.pasajero_dni,
                    'pasajero_email': pasaje.pasajero_email,
                    'precio': pasaje.precio,
                    'fecha_limite_reserva': pasaje.fecha_limite_reserva,
                },
                usuario_username='venta-web',
            )
            messages.success(
                request,
                f'¡Reserva registrada! Tu código es {pasaje.codigo}. '
                f'Tienes {_minutos_reserva()} minutos para confirmar el pago en taquilla.',
            )
            return redirect('venta_online:detalle_reserva', codigo=pasaje.codigo)
    else:
        form = DatosPasajeroForm()

    return render(
        request,
        'venta_online/reservar.html',
        {
            'salida': salida,
            'asiento': asiento,
            'form': form,
            'precio': salida.ruta.precio_pasaje,
            'minutos_reserva': _minutos_reserva(),
        },
    )


def detalle_reserva(request, codigo):
    """Confirmación de la reserva con código público y QR."""
    pasaje = _obtener_reserva(codigo)
    expirada = expirar_reserva_si_vencida(pasaje)
    segundos = 0
    if pasaje.estado == 'RESERVADO' and pasaje.fecha_limite_reserva:
        segundos = max(0, int((pasaje.fecha_limite_reserva - timezone.now()).total_seconds()))
    return render(
        request,
        'venta_online/confirmacion.html',
        {
            'pasaje': pasaje,
            'expirada': expirada,
            'qr_svg': _qr_de_reserva(request, pasaje),
            'segundos_restantes': segundos,
            'dni_mask': enmascarar_dni(pasaje.pasajero_dni),
            'telefono_mask': enmascarar_telefono(pasaje.pasajero_telefono),
            'email_mask': enmascarar_email(pasaje.pasajero_email),
            'minutos_reserva': _minutos_reserva(),
            'ultimo_pago': pasaje.ultimo_pago,
            'pago_aprobado': pasaje.pago_aprobado,
            'puede_verificar_abordaje': _puede_verificar_abordaje(request.user),
        },
    )


def ticket(request, codigo):
    """Versión imprimible de la reserva/boleto web."""
    pasaje = _obtener_reserva(codigo)
    expirar_reserva_si_vencida(pasaje)
    return render(
        request,
        'venta_online/ticket.html',
        {
            'pasaje': pasaje,
            'qr_svg': _qr_de_reserva(request, pasaje),
            'dni_mask': enmascarar_dni(pasaje.pasajero_dni),
            'minutos_reserva': _minutos_reserva(),
            'pago_aprobado': pasaje.pago_aprobado,
        },
    )


def descargar_pdf(request, codigo):
    """Descarga el boleto confirmado en PDF con código QR (solo pasajes VENDIDO)."""
    pasaje = _obtener_reserva(codigo)
    expirar_reserva_si_vencida(pasaje)
    if pasaje.estado != 'VENDIDO':
        raise Http404('El boleto aún no está confirmado.')
    url_verificacion = request.build_absolute_uri(reverse('venta_online:detalle_reserva', args=[pasaje.codigo]))
    pdf = generar_pdf_boleto(pasaje, url_verificacion, pago_aprobado=pasaje.pago_aprobado)
    response = HttpResponse(pdf, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="boleto-{pasaje.codigo}.pdf"'
    response['Cache-Control'] = 'private, no-store'
    return response


def consulta(request):
    """Formulario para consultar una reserva por código."""
    codigo_encontrado = False
    if request.GET:
        form = ConsultaReservaForm(request.GET)
        if form.is_valid():
            codigo = form.cleaned_data['codigo']
            codigo_encontrado = Pasaje.objects.filter(codigo=codigo, canal='WEB').exists()
            if codigo_encontrado:
                return redirect('venta_online:detalle_reserva', codigo=codigo)
            messages.error(request, f'No encontramos ninguna reserva con el código {codigo}.')
    else:
        form = ConsultaReservaForm()

    return render(
        request,
        'venta_online/consulta.html',
        {
            'form': form,
            'codigo_encontrado': codigo_encontrado,
        },
    )
