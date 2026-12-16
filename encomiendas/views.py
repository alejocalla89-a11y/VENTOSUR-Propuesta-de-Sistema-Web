from decimal import Decimal
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib import messages
from usuarios.decorators import rol_requerido
from flota.models import Ruta, Salida
from .models import Encomienda

def seguimiento_publico(request):
    codigo = request.GET.get('codigo', '').strip().upper()
    encomienda = None
    buscado = False

    if codigo:
        buscado = True
        encomienda = Encomienda.objects.select_related('ruta__origen', 'ruta__destino', 'salida').filter(
            codigo_guia=codigo, activo=True
        ).first()

    return render(request, 'seguimiento.html', {
        'encomienda': encomienda,
        'codigo': codigo,
        'buscado': buscado,
    })


@rol_requerido(['ADMIN', 'JEFE', 'ENCOMIENDAS'])
def lista_encomiendas(request):
    estado = request.GET.get('estado', '')
    encomiendas = Encomienda.objects.filter(activo=True).select_related('ruta__origen', 'ruta__destino', 'salida', 'encargado')
    if estado:
        encomiendas = encomiendas.filter(estado=estado)

    return render(request, 'encomiendas/lista.html', {
        'encomiendas': encomiendas,
        'estado_actual': estado,
        'estados': Encomienda.ESTADOS,
    })


@rol_requerido(['ADMIN', 'JEFE', 'ENCOMIENDAS'])
def registrar_encomienda(request):
    rutas = Ruta.objects.filter(activo=True).select_related('origen', 'destino')
    salidas = Salida.objects.filter(estado='PROGRAMADA', activo=True).select_related('ruta', 'bus')

    if request.method == 'POST':
        ruta = get_object_or_404(Ruta, id=request.POST.get('ruta_id'), activo=True)
        salida_id = request.POST.get('salida_id')
        salida = Salida.objects.filter(id=salida_id, activo=True).first() if salida_id else None

        try:
            peso = Decimal(request.POST.get('peso_kg', '1'))
            if peso <= 0:
                raise ValueError
        except Exception:
            messages.error(request, "El peso debe ser un número mayor a 0.")
            return redirect('encomiendas:registrar')

        enc = Encomienda.objects.create(
            ruta=ruta,
            salida=salida,
            remitente_dni=request.POST.get('remitente_dni', '').strip(),
            remitente_nombre=request.POST.get('remitente_nombre', '').strip(),
            destinatario_dni=request.POST.get('destinatario_dni', '').strip(),
            destinatario_nombre=request.POST.get('destinatario_nombre', '').strip(),
            destinatario_telefono=request.POST.get('destinatario_telefono', '').strip(),
            descripcion=request.POST.get('descripcion', '').strip(),
            peso_kg=peso,
            encargado=request.user,
        )
        messages.success(request, f"Encomienda registrada con guía {enc.codigo_guia} (Monto: S/ {enc.monto:.2f}).")
        return redirect('encomiendas:lista')

    return render(request, 'encomiendas/registrar.html', {'rutas': rutas, 'salidas': salidas})


@rol_requerido(['ADMIN', 'JEFE', 'ENCOMIENDAS'])
def avanzar_estado(request, encomienda_id):
    enc = get_object_or_404(Encomienda, id=encomienda_id, activo=True)
    flujo = {
        'RECIBIDA': 'EN_TRANSITO',
        'EN_TRANSITO': 'EN_DESTINO',
        'EN_DESTINO': 'ENTREGADA',
    }
    siguiente = flujo.get(enc.estado)
    if siguiente:
        enc.estado = siguiente
        enc.save()
        messages.success(request, f"Guía {enc.codigo_guia} actualizada a: {enc.get_estado_display()}.")
    else:
        messages.info(request, "Esta encomienda ya fue entregada.")
    return redirect('encomiendas:lista')


@rol_requerido(['ADMIN', 'JEFE', 'ENCOMIENDAS'])
def baja_encomienda(request, encomienda_id):
    enc = get_object_or_404(Encomienda, id=encomienda_id, activo=True)
    enc.activo = False
    enc.save()
    messages.warning(request, f"Guía {enc.codigo_guia} dada de baja lógicamente.")
    return redirect('encomiendas:lista')