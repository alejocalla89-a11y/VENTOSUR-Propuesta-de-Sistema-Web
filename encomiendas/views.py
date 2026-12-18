from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render

from flota.models import Ruta, Salida
from usuarios.decorators import ROLES_ENCOMIENDAS, rol_requerido

from .models import Encomienda
from .services import (
    avanzar_estado_encomienda,
    buscar_encomienda_por_guia,
    dar_baja_encomienda,
    listar_encomiendas_activas,
    parsear_peso_positivo,
    registrar_nueva_encomienda,
)


def seguimiento_publico(request):
    codigo = request.GET.get('codigo', '').strip().upper()
    buscado = bool(codigo)
    encomienda = buscar_encomienda_por_guia(codigo) if buscado else None

    return render(
        request,
        'seguimiento.html',
        {
            'encomienda': encomienda,
            'codigo': codigo,
            'buscado': buscado,
        },
    )


@rol_requerido(ROLES_ENCOMIENDAS)
def lista_encomiendas(request):
    estado = request.GET.get('estado', '')
    encomiendas = listar_encomiendas_activas(estado)

    return render(
        request,
        'encomiendas/lista.html',
        {
            'encomiendas': encomiendas,
            'estado_actual': estado,
            'estados': Encomienda.ESTADOS,
        },
    )


@rol_requerido(ROLES_ENCOMIENDAS)
def registrar_encomienda(request):
    rutas = Ruta.objects.filter(activo=True).select_related('origen', 'destino')
    salidas = Salida.objects.filter(estado='PROGRAMADA', activo=True).select_related('ruta', 'bus')

    if request.method == 'POST':
        ruta = get_object_or_404(Ruta, id=request.POST.get('ruta_id'), activo=True)
        salida_id = request.POST.get('salida_id')
        salida = Salida.objects.filter(id=salida_id, activo=True).first() if salida_id else None

        try:
            peso = parsear_peso_positivo(request.POST.get('peso_kg', '1'))
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect('encomiendas:registrar')

        enc = registrar_nueva_encomienda(
            request,
            ruta=ruta,
            salida=salida,
            datos=request.POST,
            peso=peso,
            encargado=request.user,
        )
        messages.success(request, f'Encomienda registrada con guía {enc.codigo_guia} (Monto: S/ {enc.monto:.2f}).')
        return redirect('encomiendas:lista')

    return render(request, 'encomiendas/registrar.html', {'rutas': rutas, 'salidas': salidas})


@rol_requerido(ROLES_ENCOMIENDAS)
def avanzar_estado(request, encomienda_id):
    enc = get_object_or_404(Encomienda, id=encomienda_id, activo=True)
    if avanzar_estado_encomienda(request, enc):
        messages.success(request, f'Guía {enc.codigo_guia} actualizada a: {enc.get_estado_display()}.')
    else:
        messages.info(request, 'Esta encomienda ya fue entregada.')
    return redirect('encomiendas:lista')


@rol_requerido(ROLES_ENCOMIENDAS)
def baja_encomienda(request, encomienda_id):
    enc = get_object_or_404(Encomienda, id=encomienda_id, activo=True)
    dar_baja_encomienda(request, enc)
    messages.warning(request, f'Guía {enc.codigo_guia} dada de baja lógicamente.')
    return redirect('encomiendas:lista')
