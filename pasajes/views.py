from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from django.db import transaction, IntegrityError
from django.utils import timezone
from usuarios.decorators import rol_requerido
from flota.models import Salida, Asiento
from .models import Pasaje

def _liberar_reservas_vencidas():
    """Libera automáticamente reservas cuyo tiempo límite ya expiró."""
    Pasaje.objects.filter(
        estado='RESERVADO',
        fecha_limite_reserva__lt=timezone.now()
    ).update(estado='ANULADO', observacion='Reserva vencida automáticamente.')


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def lista_salidas_pasajes(request):
    _liberar_reservas_vencidas()
    salidas = Salida.objects.filter(
        estado='PROGRAMADA', activo=True
    ).select_related('ruta__origen', 'ruta__destino', 'bus', 'conductor').order_by('fecha_hora_salida')

    datos_salidas = []
    for s in salidas:
        ocupados = s.pasajes.filter(estado__in=['VENDIDO', 'RESERVADO']).count()
        total = s.bus.total_asientos
        datos_salidas.append({
            'salida': s,
            'ocupados': ocupados,
            'disponibles': total - ocupados,
            'total': total,
        })

    return render(request, 'pasajes/salidas.html', {'datos_salidas': datos_salidas})


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def croquis_salida(request, salida_id):
    _liberar_reservas_vencidas()
    salida = get_object_or_404(
        Salida.objects.select_related('ruta__origen', 'ruta__destino', 'bus', 'conductor'),
        id=salida_id, activo=True
    )

    if request.method == 'POST':
        asiento_id = request.POST.get('asiento_id')
        dni = request.POST.get('pasajero_dni', '').strip()
        nombre = request.POST.get('pasajero_nombre', '').strip()
        telefono = request.POST.get('pasajero_telefono', '').strip()
        accion = request.POST.get('accion', 'VENDIDO')  # VENDIDO o RESERVADO

        if not (asiento_id and dni and nombre):
            messages.error(request, "Debes seleccionar un asiento y completar DNI y nombre del pasajero.")
            return redirect('pasajes:croquis_salida', salida_id=salida.id)

        asiento = get_object_or_404(Asiento, id=asiento_id, bus=salida.bus)

        try:
            with transaction.atomic():
                Pasaje.objects.create(
                    salida=salida,
                    asiento=asiento,
                    pasajero_dni=dni,
                    pasajero_nombre=nombre,
                    pasajero_telefono=telefono,
                    precio=salida.ruta.precio_pasaje,
                    estado=accion,
                    vendedor=request.user,
                )
            texto = "vendido" if accion == "VENDIDO" else "reservado (30 min)"
            messages.success(request, f"Asiento {asiento.numero} {texto} correctamente para {nombre}.")
        except IntegrityError:
            messages.error(request, f"El asiento {asiento.numero} ya fue ocupado por otro usuario. El croquis se ha actualizado.")

        return redirect('pasajes:croquis_salida', salida_id=salida.id)

    # Construir matriz de filas para el croquis
    pasajes_activos = {
        p.asiento_id: p
        for p in salida.pasajes.filter(estado__in=['VENDIDO', 'RESERVADO'])
    }
    asientos = salida.bus.asientos.all().order_by('fila', 'columna')
    filas = {}
    for a in asientos:
        pasaje = pasajes_activos.get(a.id)
        estado = pasaje.estado if pasaje else 'LIBRE'
        filas.setdefault(a.fila, []).append({
            'asiento': a,
            'estado': estado,
            'pasaje': pasaje,
        })

    return render(request, 'pasajes/croquis.html', {
        'salida': salida,
        'filas': filas,
    })


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def lista_pasajes(request):
    _liberar_reservas_vencidas()
    pasajes = Pasaje.objects.select_related(
        'salida__ruta__origen', 'salida__ruta__destino', 'asiento', 'vendedor'
    ).all()[:100]
    return render(request, 'pasajes/lista_pasajes.html', {'pasajes': pasajes})


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def confirmar_reserva(request, pasaje_id):
    pasaje = get_object_or_404(Pasaje, id=pasaje_id, estado='RESERVADO')
    pasaje.estado = 'VENDIDO'
    pasaje.fecha_limite_reserva = None
    pasaje.save()
    messages.success(request, f"Reserva del boleto #{pasaje.id} confirmada como VENDIDA.")
    return redirect('pasajes:lista_pasajes')


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def anular_pasaje(request, pasaje_id):
    pasaje = get_object_or_404(Pasaje, id=pasaje_id)
    if not pasaje.puede_anular_o_postergar:
        messages.error(request, "No se puede anular: faltan menos de 2 horas para la salida o el pasaje ya no está activo.")
        return redirect('pasajes:lista_pasajes')

    pasaje.estado = 'ANULADO'
    pasaje.observacion = f"Anulado por {request.user.username}"
    pasaje.save()
    messages.warning(request, f"Boleto #{pasaje.id} anulado. El asiento {pasaje.asiento.numero} ha quedado libre.")
    return redirect('pasajes:lista_pasajes')


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def postergar_pasaje(request, pasaje_id):
    pasaje = get_object_or_404(Pasaje, id=pasaje_id)
    if not pasaje.puede_anular_o_postergar:
        messages.error(request, "No se puede postergar: faltan menos de 2 horas para la salida o el pasaje no está activo.")
        return redirect('pasajes:lista_pasajes')

    salidas_disponibles = Salida.objects.filter(
        ruta=pasaje.salida.ruta, estado='PROGRAMADA', activo=True
    ).exclude(id=pasaje.salida_id).order_by('fecha_hora_salida')

    if request.method == 'POST':
        nueva_salida_id = request.POST.get('nueva_salida_id')
        nueva_salida = get_object_or_404(Salida, id=nueva_salida_id, estado='PROGRAMADA', activo=True)

        ocupados_ids = nueva_salida.pasajes.filter(
            estado__in=['VENDIDO', 'RESERVADO']
        ).values_list('asiento_id', flat=True)
        asiento_libre = nueva_salida.bus.asientos.exclude(id__in=ocupados_ids).first()

        if not asiento_libre:
            messages.error(request, "La salida seleccionada no tiene asientos disponibles.")
            return redirect('pasajes:postergar_pasaje', pasaje_id=pasaje.id)

        with transaction.atomic():
            pasaje.estado = 'POSTERGADO'
            pasaje.observacion = f"Postergado a salida #{nueva_salida.id}"
            pasaje.save()

            Pasaje.objects.create(
                salida=nueva_salida,
                asiento=asiento_libre,
                pasajero_dni=pasaje.pasajero_dni,
                pasajero_nombre=pasaje.pasajero_nombre,
                pasajero_telefono=pasaje.pasajero_telefono,
                precio=pasaje.precio,
                estado='VENDIDO',
                vendedor=request.user,
                pasaje_anterior=pasaje,
                observacion=f"Reprogramado desde boleto #{pasaje.id}"
            )

        messages.success(request, f"Pasaje postergado correctamente. Nuevo asiento asignado: {asiento_libre.numero}.")
        return redirect('pasajes:lista_pasajes')

    return render(request, 'pasajes/postergar.html', {
        'pasaje': pasaje,
        'salidas_disponibles': salidas_disponibles,
    })


@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO'])
def manifiesto_pasajeros(request, salida_id):
    salida = get_object_or_404(
        Salida.objects.select_related('ruta__origen', 'ruta__destino', 'bus', 'conductor'),
        id=salida_id
    )
    pasajes = salida.pasajes.filter(estado='VENDIDO').select_related('asiento').order_by('asiento__numero')
    return render(request, 'pasajes/manifiesto.html', {
        'salida': salida,
        'pasajes': pasajes,
    })