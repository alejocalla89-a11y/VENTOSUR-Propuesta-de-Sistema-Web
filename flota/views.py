"""
Views CRUD para la app Flota.
"""

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from auditoria.models import AuditLog
from auditoria.services import CAMPOS_PRECIO_RUTA, calcular_cambios, registrar_auditoria, resumen_cambios, snapshot
from usuarios.decorators import rol_requerido

from .forms import AgenciaForm, BusForm, ConductorForm, RutaForm, SalidaForm
from .models import Agencia, Bus, Conductor, Ruta, Salida

CAMPOS_AGENCIA = ('nombre', 'ciudad', 'direccion', 'telefono', 'activo')
CAMPOS_RUTA = (
    'origen',
    'destino',
    'precio_pasaje',
    'tarifa_base_encomienda',
    'tarifa_kg_encomienda',
    'duracion_horas',
    'activo',
)
CAMPOS_BUS = ('placa', 'modelo', 'filas', 'columnas', 'activo')
CAMPOS_CONDUCTOR = ('dni', 'nombres', 'licencia', 'telefono', 'activo')
CAMPOS_SALIDA = ('ruta', 'bus', 'conductor', 'fecha_hora_salida', 'estado', 'activo')

# =============================================================================
# AGENCIAS
# =============================================================================


@rol_requerido(['ADMIN', 'JEFE'])
def lista_agencias(request):
    """Lista de agencias con búsqueda y paginación."""
    q = request.GET.get('q', '').strip()
    agencias = Agencia.objects.all()

    if q:
        agencias = agencias.filter(Q(nombre__icontains=q) | Q(ciudad__icontains=q) | Q(direccion__icontains=q))

    agencias = agencias.annotate(
        usuarios_count=Count('usuarios', distinct=True),
        rutas_origen_count=Count('rutas_origen', distinct=True),
        rutas_destino_count=Count('rutas_destino', distinct=True),
        cierres_caja_count=Count('cierres_caja', distinct=True),
    ).order_by('ciudad', 'nombre')

    paginator = Paginator(agencias, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(
        request,
        'flota/agencias/lista.html',
        {
            'page_obj': page_obj,
            'query': q,
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def crear_agencia(request):
    """Crear nueva agencia."""
    if request.method == 'POST':
        form = AgenciaForm(request.POST)
        if form.is_valid():
            agencia = form.save()
            registrar_auditoria(
                request,
                accion=AuditLog.ACCION_CREAR,
                entidad='Agencia',
                entidad_id=agencia.pk,
                descripcion=f'Agencia "{agencia.nombre}" creada ({agencia.ciudad})',
                datos=snapshot(agencia, ('nombre', 'ciudad', 'direccion', 'telefono', 'activo')),
            )
            messages.success(request, f'Agencia "{agencia.nombre}" creada correctamente.')
            return redirect('flota:lista_agencias')
    else:
        form = AgenciaForm()

    return render(
        request,
        'flota/agencias/form.html',
        {
            'form': form,
            'titulo': 'Nueva Agencia',
            'accion': 'Crear',
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def editar_agencia(request, agencia_id):
    """Editar agencia existente."""
    agencia = get_object_or_404(Agencia, id=agencia_id)
    antes = snapshot(agencia, CAMPOS_AGENCIA)

    if request.method == 'POST':
        form = AgenciaForm(request.POST, instance=agencia)
        if form.is_valid():
            agencia = form.save()
            cambios = calcular_cambios(antes, snapshot(agencia, CAMPOS_AGENCIA))
            if cambios:
                registrar_auditoria(
                    request,
                    accion=AuditLog.ACCION_EDITAR,
                    entidad='Agencia',
                    entidad_id=agencia.pk,
                    descripcion=f'Agencia "{agencia.nombre}" actualizada ({resumen_cambios(cambios)})',
                    datos={'cambios': cambios},
                )
            messages.success(request, f'Agencia "{agencia.nombre}" actualizada correctamente.')
            return redirect('flota:lista_agencias')
    else:
        form = AgenciaForm(instance=agencia)

    return render(
        request,
        'flota/agencias/form.html',
        {
            'form': form,
            'agencia': agencia,
            'titulo': f'Editar: {agencia.nombre}',
            'accion': 'Actualizar',
        },
    )


@rol_requerido(['ADMIN'])
def eliminar_agencia(request, agencia_id):
    """Eliminar agencia (solo si no tiene dependencias)."""
    agencia = get_object_or_404(Agencia, id=agencia_id)

    # Verificar dependencias
    deps = []
    if agencia.usuarios.exists():
        deps.append(f'{agencia.usuarios.count()} usuarios')
    if agencia.rutas_origen.exists():
        deps.append(f'{agencia.rutas_origen.count()} rutas como origen')
    if agencia.rutas_destino.exists():
        deps.append(f'{agencia.rutas_destino.count()} rutas como destino')
    if agencia.cierres_caja.exists():
        deps.append(f'{agencia.cierres_caja.count()} cierres de caja')

    if deps and request.method == 'POST':
        messages.error(request, f'No se puede eliminar: tiene {", ".join(deps)}.')
        return redirect('flota:lista_agencias')

    if request.method == 'POST':
        agencia_id = agencia.pk
        nombre = agencia.nombre
        agencia.delete()
        registrar_auditoria(
            request,
            accion=AuditLog.ACCION_ELIMINAR,
            entidad='Agencia',
            entidad_id=agencia_id,
            descripcion=f'Agencia "{nombre}" eliminada',
            datos={'nombre': nombre},
        )
        messages.success(request, f'Agencia "{nombre}" eliminada.')
        return redirect('flota:lista_agencias')

    return render(
        request,
        'flota/agencias/confirmar_eliminar.html',
        {
            'agencia': agencia,
            'dependencias': deps,
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def toggle_agencia(request, agencia_id):
    """Activar/Desactivar agencia via AJAX."""
    agencia = get_object_or_404(Agencia, id=agencia_id)
    agencia.activo = not agencia.activo
    agencia.save()
    registrar_auditoria(
        request,
        accion=AuditLog.ACCION_ACTIVAR if agencia.activo else AuditLog.ACCION_DESACTIVAR,
        entidad='Agencia',
        entidad_id=agencia.pk,
        descripcion=f'Agencia "{agencia.nombre}" {"activada" if agencia.activo else "desactivada"}',
        datos={'activo': agencia.activo},
    )

    return JsonResponse(
        {
            'success': True,
            'activo': agencia.activo,
            'mensaje': f'Agencia {"activada" if agencia.activo else "desactivada"}.',
        }
    )


# =============================================================================
# RUTAS
# =============================================================================


@rol_requerido(['ADMIN', 'JEFE'])
def lista_rutas(request):
    """Lista de rutas con filtros."""
    q = request.GET.get('q', '').strip()
    origen_id = request.GET.get('origen')
    destino_id = request.GET.get('destino')
    activo = request.GET.get('activo')

    rutas = Ruta.objects.select_related('origen', 'destino').all()

    if q:
        rutas = rutas.filter(
            Q(origen__nombre__icontains=q)
            | Q(origen__ciudad__icontains=q)
            | Q(destino__nombre__icontains=q)
            | Q(destino__ciudad__icontains=q)
        )
    if origen_id:
        rutas = rutas.filter(origen_id=origen_id)
    if destino_id:
        rutas = rutas.filter(destino_id=destino_id)
    if activo in ('true', 'false'):
        rutas = rutas.filter(activo=activo == 'true')

    rutas = rutas.annotate(
        salidas_count=Count('salidas'), salidas_programadas=Count('salidas', filter=Q(salidas__estado='PROGRAMADA'))
    ).order_by('origen__ciudad', 'destino__ciudad')

    paginator = Paginator(rutas, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    agencias = Agencia.objects.filter(activo=True).order_by('ciudad', 'nombre')

    return render(
        request,
        'flota/rutas/lista.html',
        {
            'page_obj': page_obj,
            'query': q,
            'agencias': agencias,
            'origen_id': origen_id,
            'destino_id': destino_id,
            'activo': activo,
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def crear_ruta(request):
    """Crear nueva ruta."""
    if request.method == 'POST':
        form = RutaForm(request.POST)
        if form.is_valid():
            ruta = form.save()
            registrar_auditoria(
                request,
                accion=AuditLog.ACCION_CREAR,
                entidad='Ruta',
                entidad_id=ruta.pk,
                descripcion=f'Ruta "{ruta}" creada (pasaje S/ {ruta.precio_pasaje})',
                datos=snapshot(ruta, CAMPOS_RUTA),
            )
            messages.success(request, f'Ruta "{ruta}" creada correctamente.')
            return redirect('flota:lista_rutas')
    else:
        form = RutaForm()

    return render(
        request,
        'flota/rutas/form.html',
        {
            'form': form,
            'titulo': 'Nueva Ruta',
            'accion': 'Crear',
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def editar_ruta(request, ruta_id):
    """Editar ruta existente."""
    ruta = get_object_or_404(Ruta, id=ruta_id)
    antes = snapshot(ruta, CAMPOS_RUTA)

    if request.method == 'POST':
        form = RutaForm(request.POST, instance=ruta)
        if form.is_valid():
            ruta = form.save()
            cambios = calcular_cambios(antes, snapshot(ruta, CAMPOS_RUTA))
            if cambios:
                registrar_auditoria(
                    request,
                    accion=AuditLog.ACCION_EDITAR,
                    entidad='Ruta',
                    entidad_id=ruta.pk,
                    descripcion=f'Ruta "{ruta}" actualizada ({resumen_cambios(cambios)})',
                    datos={'cambios': cambios},
                )
                cambios_precio = {campo: cambios[campo] for campo in CAMPOS_PRECIO_RUTA if campo in cambios}
                if cambios_precio:
                    registrar_auditoria(
                        request,
                        accion=AuditLog.ACCION_CAMBIO_PRECIO,
                        entidad='Ruta',
                        entidad_id=ruta.pk,
                        descripcion=f'Precios de la ruta "{ruta}" actualizados',
                        datos={'ruta': str(ruta), 'cambios': cambios_precio},
                    )
            messages.success(request, f'Ruta "{ruta}" actualizada correctamente.')
            return redirect('flota:lista_rutas')
    else:
        form = RutaForm(instance=ruta)

    return render(
        request,
        'flota/rutas/form.html',
        {
            'form': form,
            'ruta': ruta,
            'titulo': f'Editar: {ruta}',
            'accion': 'Actualizar',
        },
    )


@rol_requerido(['ADMIN'])
def eliminar_ruta(request, ruta_id):
    """Eliminar ruta (solo si no tiene salidas)."""
    ruta = get_object_or_404(Ruta, id=ruta_id)

    if ruta.salidas.exists() and request.method == 'POST':
        messages.error(request, f'No se puede eliminar: tiene {ruta.salidas.count()} salidas asociadas.')
        return redirect('flota:lista_rutas')

    if request.method == 'POST':
        ruta_id = ruta.pk
        str_ruta = str(ruta)
        ruta.delete()
        registrar_auditoria(
            request,
            accion=AuditLog.ACCION_ELIMINAR,
            entidad='Ruta',
            entidad_id=ruta_id,
            descripcion=f'Ruta "{str_ruta}" eliminada',
            datos={'ruta': str_ruta},
        )
        messages.success(request, f'Ruta "{str_ruta}" eliminada.')
        return redirect('flota:lista_rutas')

    ruta.salidas_count = ruta.salidas.count()
    return render(
        request,
        'flota/rutas/confirmar_eliminar.html',
        {
            'ruta': ruta,
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def toggle_ruta(request, ruta_id):
    """Activar/Desactivar ruta via AJAX."""
    ruta = get_object_or_404(Ruta, id=ruta_id)
    ruta.activo = not ruta.activo
    ruta.save()
    registrar_auditoria(
        request,
        accion=AuditLog.ACCION_ACTIVAR if ruta.activo else AuditLog.ACCION_DESACTIVAR,
        entidad='Ruta',
        entidad_id=ruta.pk,
        descripcion=f'Ruta "{ruta}" {"activada" if ruta.activo else "desactivada"}',
        datos={'activo': ruta.activo},
    )

    return JsonResponse(
        {'success': True, 'activo': ruta.activo, 'mensaje': f'Ruta {"activada" if ruta.activo else "desactivada"}.'}
    )


# =============================================================================
# BUSES
# =============================================================================


@rol_requerido(['ADMIN', 'JEFE'])
def lista_buses(request):
    """Lista de buses."""
    q = request.GET.get('q', '').strip()
    activo = request.GET.get('activo')

    buses = Bus.objects.all()

    if q:
        buses = buses.filter(Q(placa__icontains=q) | Q(modelo__icontains=q))
    if activo in ('true', 'false'):
        buses = buses.filter(activo=activo == 'true')

    buses = buses.annotate(
        salidas_count=Count('salidas'), salidas_programadas=Count('salidas', filter=Q(salidas__estado='PROGRAMADA'))
    ).order_by('-id')

    paginator = Paginator(buses, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(
        request,
        'flota/buses/lista.html',
        {
            'page_obj': page_obj,
            'query': q,
            'activo': activo,
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def crear_bus(request):
    """Crear nuevo bus (genera asientos automáticamente)."""
    if request.method == 'POST':
        form = BusForm(request.POST)
        if form.is_valid():
            bus = form.save()
            registrar_auditoria(
                request,
                accion=AuditLog.ACCION_CREAR,
                entidad='Bus',
                entidad_id=bus.pk,
                descripcion=f'Bus "{bus.placa}" creado ({bus.modelo}, {bus.total_asientos} asientos)',
                datos={
                    'placa': bus.placa,
                    'modelo': bus.modelo,
                    'filas': bus.filas,
                    'columnas': bus.columnas,
                    'total_asientos': bus.total_asientos,
                    'activo': bus.activo,
                },
            )
            messages.success(
                request, f'Bus "{bus.placa}" creado con {bus.total_asientos} asientos generados automáticamente.'
            )
            return redirect('flota:lista_buses')
    else:
        form = BusForm()

    return render(
        request,
        'flota/buses/form.html',
        {
            'form': form,
            'titulo': 'Nuevo Bus',
            'accion': 'Crear',
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def editar_bus(request, bus_id):
    """Editar bus (no regenera asientos)."""
    bus = get_object_or_404(Bus, id=bus_id)
    antes = snapshot(bus, CAMPOS_BUS)

    if request.method == 'POST':
        form = BusForm(request.POST, instance=bus)
        if form.is_valid():
            # No permitir cambiar filas/columnas si ya tiene salidas
            if bus.salidas.exists() and (
                form.cleaned_data['filas'] != bus.filas or form.cleaned_data['columnas'] != bus.columnas
            ):
                messages.error(request, 'No se puede cambiar filas/columnas: el bus tiene salidas programadas.')
            else:
                bus = form.save()
                cambios = calcular_cambios(antes, snapshot(bus, CAMPOS_BUS))
                if cambios:
                    registrar_auditoria(
                        request,
                        accion=AuditLog.ACCION_EDITAR,
                        entidad='Bus',
                        entidad_id=bus.pk,
                        descripcion=f'Bus "{bus.placa}" actualizado ({resumen_cambios(cambios)})',
                        datos={'cambios': cambios},
                    )
                messages.success(request, f'Bus "{bus.placa}" actualizado.')
                return redirect('flota:lista_buses')
    else:
        form = BusForm(instance=bus)

    bus.salidas_count = bus.salidas.count()
    return render(
        request,
        'flota/buses/form.html',
        {
            'form': form,
            'bus': bus,
            'titulo': f'Editar: {bus.placa}',
            'accion': 'Actualizar',
        },
    )


@rol_requerido(['ADMIN'])
def eliminar_bus(request, bus_id):
    """Eliminar bus (solo si no tiene salidas)."""
    bus = get_object_or_404(Bus, id=bus_id)

    if bus.salidas.exists() and request.method == 'POST':
        messages.error(request, f'No se puede eliminar: tiene {bus.salidas.count()} salidas asociadas.')
        return redirect('flota:lista_buses')

    if request.method == 'POST':
        bus_id = bus.pk
        placa = bus.placa
        bus.delete()
        registrar_auditoria(
            request,
            accion=AuditLog.ACCION_ELIMINAR,
            entidad='Bus',
            entidad_id=bus_id,
            descripcion=f'Bus "{placa}" eliminado',
            datos={'placa': placa},
        )
        messages.success(request, f'Bus "{placa}" eliminado.')
        return redirect('flota:lista_buses')

    bus.salidas_count = bus.salidas.count()
    return render(
        request,
        'flota/buses/confirmar_eliminar.html',
        {
            'bus': bus,
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def detalle_bus(request, bus_id):
    """Ver croquis de asientos del bus."""
    bus = get_object_or_404(Bus.objects.prefetch_related('asientos'), id=bus_id)

    # Construir matriz de filas
    filas = {}
    for a in bus.asientos.order_by('fila', 'columna'):
        filas.setdefault(a.fila, []).append(a)

    return render(
        request,
        'flota/buses/detalle.html',
        {
            'bus': bus,
            'filas': filas,
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def toggle_bus(request, bus_id):
    """Activar/Desactivar bus via AJAX."""
    bus = get_object_or_404(Bus, id=bus_id)
    bus.activo = not bus.activo
    bus.save()
    registrar_auditoria(
        request,
        accion=AuditLog.ACCION_ACTIVAR if bus.activo else AuditLog.ACCION_DESACTIVAR,
        entidad='Bus',
        entidad_id=bus.pk,
        descripcion=f'Bus "{bus.placa}" {"activado" if bus.activo else "desactivado"}',
        datos={'activo': bus.activo},
    )

    return JsonResponse(
        {'success': True, 'activo': bus.activo, 'mensaje': f'Bus {"activado" if bus.activo else "desactivado"}.'}
    )


# =============================================================================
# CONDUCTORES
# =============================================================================


@rol_requerido(['ADMIN', 'JEFE'])
def lista_conductores(request):
    """Lista de conductores."""
    q = request.GET.get('q', '').strip()
    activo = request.GET.get('activo')

    conductores = Conductor.objects.all()

    if q:
        conductores = conductores.filter(Q(dni__icontains=q) | Q(nombres__icontains=q) | Q(licencia__icontains=q))
    if activo in ('true', 'false'):
        conductores = conductores.filter(activo=activo == 'true')

    conductores = conductores.annotate(
        salidas_count=Count('salidas'), salidas_programadas=Count('salidas', filter=Q(salidas__estado='PROGRAMADA'))
    ).order_by('nombres')

    paginator = Paginator(conductores, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(
        request,
        'flota/conductores/lista.html',
        {
            'page_obj': page_obj,
            'query': q,
            'activo': activo,
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def crear_conductor(request):
    """Crear nuevo conductor."""
    if request.method == 'POST':
        form = ConductorForm(request.POST)
        if form.is_valid():
            conductor = form.save()
            registrar_auditoria(
                request,
                accion=AuditLog.ACCION_CREAR,
                entidad='Conductor',
                entidad_id=conductor.pk,
                descripcion=f'Conductor "{conductor.nombres}" creado (DNI {conductor.dni})',
                datos=snapshot(conductor, ('dni', 'nombres', 'licencia', 'telefono', 'activo')),
            )
            messages.success(request, f'Conductor "{conductor.nombres}" creado.')
            return redirect('flota:lista_conductores')
    else:
        form = ConductorForm()

    return render(
        request,
        'flota/conductores/form.html',
        {
            'form': form,
            'titulo': 'Nuevo Conductor',
            'accion': 'Crear',
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def editar_conductor(request, conductor_id):
    """Editar conductor."""
    conductor = get_object_or_404(Conductor, id=conductor_id)
    antes = snapshot(conductor, CAMPOS_CONDUCTOR)

    if request.method == 'POST':
        form = ConductorForm(request.POST, instance=conductor)
        if form.is_valid():
            conductor = form.save()
            cambios = calcular_cambios(antes, snapshot(conductor, CAMPOS_CONDUCTOR))
            if cambios:
                registrar_auditoria(
                    request,
                    accion=AuditLog.ACCION_EDITAR,
                    entidad='Conductor',
                    entidad_id=conductor.pk,
                    descripcion=f'Conductor "{conductor.nombres}" actualizado ({resumen_cambios(cambios)})',
                    datos={'cambios': cambios},
                )
            messages.success(request, f'Conductor "{conductor.nombres}" actualizado.')
            return redirect('flota:lista_conductores')
    else:
        form = ConductorForm(instance=conductor)

    return render(
        request,
        'flota/conductores/form.html',
        {
            'form': form,
            'conductor': conductor,
            'titulo': f'Editar: {conductor.nombres}',
            'accion': 'Actualizar',
        },
    )


@rol_requerido(['ADMIN'])
def eliminar_conductor(request, conductor_id):
    """Eliminar conductor."""
    conductor = get_object_or_404(Conductor, id=conductor_id)

    if conductor.salidas.exists() and request.method == 'POST':
        messages.error(request, f'No se puede eliminar: tiene {conductor.salidas.count()} salidas asociadas.')
        return redirect('flota:lista_conductores')

    if request.method == 'POST':
        conductor_id = conductor.pk
        nombre = conductor.nombres
        conductor.delete()
        registrar_auditoria(
            request,
            accion=AuditLog.ACCION_ELIMINAR,
            entidad='Conductor',
            entidad_id=conductor_id,
            descripcion=f'Conductor "{nombre}" eliminado',
            datos={'nombres': nombre},
        )
        messages.success(request, f'Conductor "{nombre}" eliminado.')
        return redirect('flota:lista_conductores')

    conductor.salidas_count = conductor.salidas.count()
    return render(
        request,
        'flota/conductores/confirmar_eliminar.html',
        {
            'conductor': conductor,
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def toggle_conductor(request, conductor_id):
    """Activar/Desactivar conductor via AJAX."""
    conductor = get_object_or_404(Conductor, id=conductor_id)
    conductor.activo = not conductor.activo
    conductor.save()
    registrar_auditoria(
        request,
        accion=AuditLog.ACCION_ACTIVAR if conductor.activo else AuditLog.ACCION_DESACTIVAR,
        entidad='Conductor',
        entidad_id=conductor.pk,
        descripcion=f'Conductor "{conductor.nombres}" {"activado" if conductor.activo else "desactivado"}',
        datos={'activo': conductor.activo},
    )

    return JsonResponse(
        {
            'success': True,
            'activo': conductor.activo,
            'mensaje': f'Conductor {"activado" if conductor.activo else "desactivado"}.',
        }
    )


# =============================================================================
# SALIDAS
# =============================================================================


@rol_requerido(['ADMIN', 'JEFE'])
def lista_salidas(request):
    """Lista de salidas con filtros avanzados."""
    q = request.GET.get('q', '').strip()
    estado = request.GET.get('estado')
    ruta_id = request.GET.get('ruta')
    bus_id = request.GET.get('bus')
    fecha_desde = request.GET.get('fecha_desde')
    fecha_hasta = request.GET.get('fecha_hasta')
    activo = request.GET.get('activo')

    salidas = Salida.objects.select_related('ruta__origen', 'ruta__destino', 'bus', 'conductor').all()

    if q:
        salidas = salidas.filter(
            Q(ruta__origen__nombre__icontains=q)
            | Q(ruta__destino__nombre__icontains=q)
            | Q(bus__placa__icontains=q)
            | Q(conductor__nombres__icontains=q)
        )
    if estado:
        salidas = salidas.filter(estado=estado)
    if ruta_id:
        salidas = salidas.filter(ruta_id=ruta_id)
    if bus_id:
        salidas = salidas.filter(bus_id=bus_id)
    if fecha_desde:
        salidas = salidas.filter(fecha_hora_salida__date__gte=fecha_desde)
    if fecha_hasta:
        salidas = salidas.filter(fecha_hora_salida__date__lte=fecha_hasta)
    if activo in ('true', 'false'):
        salidas = salidas.filter(activo=activo == 'true')

    salidas = salidas.annotate(
        pasajes_vendidos=Count('pasajes', filter=Q(pasajes__estado='VENDIDO')),
        pasajes_reservados=Count('pasajes', filter=Q(pasajes__estado='RESERVADO')),
    ).order_by('-fecha_hora_salida')

    paginator = Paginator(salidas, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    # Para filtros
    rutas = Ruta.objects.filter(activo=True).select_related('origen', 'destino')
    buses = Bus.objects.filter(activo=True)

    return render(
        request,
        'flota/salidas/lista.html',
        {
            'page_obj': page_obj,
            'query': q,
            'estado': estado,
            'ruta_id': ruta_id,
            'bus_id': bus_id,
            'fecha_desde': fecha_desde,
            'fecha_hasta': fecha_hasta,
            'activo': activo,
            'rutas': rutas,
            'buses': buses,
            'estados': Salida.ESTADOS,
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def crear_salida(request):
    """Crear nueva salida programada."""
    if request.method == 'POST':
        form = SalidaForm(request.POST)
        if form.is_valid():
            salida = form.save()
            registrar_auditoria(
                request,
                accion=AuditLog.ACCION_CREAR,
                entidad='Salida',
                entidad_id=salida.pk,
                descripcion=f'Salida "{salida}" programada',
                datos=snapshot(salida, CAMPOS_SALIDA),
            )
            messages.success(request, f'Salida {salida} programada correctamente.')
            return redirect('flota:lista_salidas')
    else:
        form = SalidaForm()

    return render(
        request,
        'flota/salidas/form.html',
        {
            'form': form,
            'titulo': 'Nueva Salida',
            'accion': 'Programar',
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def editar_salida(request, salida_id):
    """Editar salida (solo si está PROGRAMADA)."""
    salida = get_object_or_404(Salida, id=salida_id)
    antes = snapshot(salida, CAMPOS_SALIDA)

    if salida.estado != 'PROGRAMADA' and request.method == 'POST':
        messages.error(request, 'Solo se pueden editar salidas en estado PROGRAMADA.')
        return redirect('flota:lista_salidas')

    if request.method == 'POST':
        form = SalidaForm(request.POST, instance=salida)
        if form.is_valid():
            salida = form.save()
            cambios = calcular_cambios(antes, snapshot(salida, CAMPOS_SALIDA))
            if cambios:
                registrar_auditoria(
                    request,
                    accion=AuditLog.ACCION_EDITAR,
                    entidad='Salida',
                    entidad_id=salida.pk,
                    descripcion=f'Salida "{salida}" actualizada ({resumen_cambios(cambios)})',
                    datos={'cambios': cambios},
                )
            messages.success(request, f'Salida {salida} actualizada.')
            return redirect('flota:lista_salidas')
    else:
        form = SalidaForm(instance=salida)

    return render(
        request,
        'flota/salidas/form.html',
        {
            'form': form,
            'salida': salida,
            'titulo': f'Editar: {salida}',
            'accion': 'Actualizar',
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def cancelar_salida(request, salida_id):
    """Cancelar salida (cambiar estado a CANCELADA)."""
    salida = get_object_or_404(Salida, id=salida_id)

    if salida.estado not in ['PROGRAMADA', 'EN_CURSO']:
        messages.error(request, f'No se puede cancelar: estado actual es {salida.get_estado_display()}.')
        return redirect('flota:lista_salidas')

    if request.method == 'POST':
        salida_id = salida.pk
        descripcion_salida = str(salida)
        estado_anterior = salida.get_estado_display()
        salida.estado = 'CANCELADA'
        salida.save()

        # Liberar asientos (anular pasajes reservados/vendidos)
        from pasajes.models import Pasaje

        pasajes_anulados = Pasaje.objects.filter(salida=salida, estado__in=['VENDIDO', 'RESERVADO']).update(
            estado='ANULADO', observacion='Salida cancelada por administración'
        )
        registrar_auditoria(
            request,
            accion=AuditLog.ACCION_CANCELAR_SALIDA,
            entidad='Salida',
            entidad_id=salida_id,
            descripcion=(
                f'Salida "{descripcion_salida}" cancelada (estado anterior: {estado_anterior}); '
                f'{pasajes_anulados} pasaje(s) anulado(s)'
            ),
            datos={
                'estado_anterior': estado_anterior,
                'estado_nuevo': 'CANCELADA',
                'pasajes_anulados': pasajes_anulados,
            },
        )

        messages.success(request, f'Salida {salida} cancelada. Pasajes anulados automáticamente.')
        return redirect('flota:lista_salidas')

    return render(
        request,
        'flota/salidas/confirmar_cancelar.html',
        {
            'salida': salida,
        },
    )


@rol_requerido(['ADMIN', 'JEFE'])
def cambiar_estado_salida(request, salida_id):
    """Cambiar estado de salida (AJAX para acciones rápidas)."""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Método no permitido'}, status=405)

    salida = get_object_or_404(Salida, id=salida_id)
    nuevo_estado = request.POST.get('estado')

    estados_validos = dict(Salida.ESTADOS).keys()
    if nuevo_estado not in estados_validos:
        return JsonResponse({'success': False, 'error': 'Estado inválido'}, status=400)

    # Validar transiciones
    transiciones = {
        'PROGRAMADA': ['EN_CURSO', 'CANCELADA'],
        'EN_CURSO': ['FINALIZADA', 'CANCELADA'],
    }

    if salida.estado in transiciones and nuevo_estado not in transiciones[salida.estado]:
        return JsonResponse(
            {
                'success': False,
                'error': f'No se puede cambiar de {salida.get_estado_display()} a {dict(Salida.ESTADOS)[nuevo_estado]}',
            },
            status=400,
        )

    estado_anterior = salida.get_estado_display()
    salida_id = salida.pk
    descripcion_salida = str(salida)
    salida.estado = nuevo_estado
    salida.save()
    registrar_auditoria(
        request,
        accion=AuditLog.ACCION_CAMBIAR_ESTADO_SALIDA,
        entidad='Salida',
        entidad_id=salida_id,
        descripcion=(
            f'Estado de la salida "{descripcion_salida}" cambiado de {estado_anterior} a {salida.get_estado_display()}'
        ),
        datos={
            'salida': descripcion_salida,
            'estado_anterior': estado_anterior,
            'estado_nuevo': salida.estado,
        },
    )

    return JsonResponse(
        {
            'success': True,
            'estado': salida.estado,
            'estado_display': salida.get_estado_display(),
            'mensaje': f'Estado cambiado de {estado_anterior} a {salida.get_estado_display()}.',
        }
    )


# =============================================================================
# DASHBOARD FLOTA
# =============================================================================


@rol_requerido(['ADMIN', 'JEFE'])
def dashboard_flota(request):
    """Dashboard de flota con métricas."""
    from datetime import timedelta

    from django.utils import timezone

    hoy = timezone.localdate()
    hace_7_dias = hoy - timedelta(days=7)
    hace_30_dias = hoy - timedelta(days=30)

    context = {
        'total_agencias': Agencia.objects.filter(activo=True).count(),
        'total_rutas': Ruta.objects.filter(activo=True).count(),
        'total_buses': Bus.objects.filter(activo=True).count(),
        'total_conductores': Conductor.objects.filter(activo=True).count(),
        'salidas_hoy': Salida.objects.filter(fecha_hora_salida__date=hoy, activo=True).count(),
        'salidas_semana': Salida.objects.filter(fecha_hora_salida__date__gte=hace_7_dias, activo=True).count(),
        'salidas_mes': Salida.objects.filter(fecha_hora_salida__date__gte=hace_30_dias, activo=True).count(),
        'salidas_programadas': Salida.objects.filter(estado='PROGRAMADA', activo=True).count(),
        'salidas_en_curso': Salida.objects.filter(estado='EN_CURSO', activo=True).count(),
        'buses_con_salidas_hoy': Bus.objects.filter(salidas__fecha_hora_salida__date=hoy, salidas__activo=True)
        .distinct()
        .count(),
    }

    return render(request, 'flota/dashboard.html', context)
