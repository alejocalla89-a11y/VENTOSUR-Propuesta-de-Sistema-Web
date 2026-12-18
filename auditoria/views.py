"""
Vistas de consulta y exportación de la auditoría (solo ADMIN).
"""

import csv
import json
from datetime import date

from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from usuarios.decorators import rol_requerido

from .models import AuditLog

PREFIJOS_FORMULA_CSV = ('=', '+', '-', '@', '\t', '\r')


def _parsear_fecha(valor):
    if not valor:
        return None
    try:
        return date.fromisoformat(valor)
    except (TypeError, ValueError):
        return None


def _filtrar_auditoria(request):
    """Aplica los filtros del querystring y devuelve (queryset, filtros normalizados)."""
    logs = AuditLog.objects.select_related('usuario').all()

    q = request.GET.get('q', '').strip()
    usuario = request.GET.get('usuario', '').strip()
    accion = request.GET.get('accion', '').strip()
    entidad = request.GET.get('entidad', '').strip()
    desde = _parsear_fecha(request.GET.get('desde', '').strip())
    hasta = _parsear_fecha(request.GET.get('hasta', '').strip())

    if q:
        logs = logs.filter(
            Q(descripcion__icontains=q)
            | Q(entidad__icontains=q)
            | Q(entidad_id__icontains=q)
            | Q(usuario_username__icontains=q)
        )
    if usuario:
        logs = logs.filter(usuario_username=usuario)
    if accion:
        logs = logs.filter(accion=accion)
    if entidad:
        logs = logs.filter(entidad=entidad)
    if desde:
        logs = logs.filter(fecha__date__gte=desde)
    if hasta:
        logs = logs.filter(fecha__date__lte=hasta)

    filtros = {
        'q': q,
        'usuario': usuario,
        'accion': accion,
        'entidad': entidad,
        'desde': desde.isoformat() if desde else '',
        'hasta': hasta.isoformat() if hasta else '',
    }
    return logs, filtros


def _celda_csv(valor):
    """Evita inyección de fórmulas al abrir el CSV en Excel/LibreOffice."""
    texto = '' if valor is None else str(valor)
    if texto.startswith(PREFIJOS_FORMULA_CSV):
        return f"'{texto}"
    return texto


def _exportar_csv(logs):
    ahora = timezone.localtime()
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="auditoria_{ahora:%Y%m%d_%H%M}.csv"'
    response.write('\ufeff')  # BOM para que Excel reconozca UTF-8

    writer = csv.writer(response)
    writer.writerow(['Fecha', 'Usuario', 'Acción', 'Entidad', 'ID entidad', 'Descripción', 'IP', 'User-Agent', 'Datos'])
    for log in logs.iterator():
        writer.writerow(
            [
                _celda_csv(timezone.localtime(log.fecha).strftime('%Y-%m-%d %H:%M:%S')),
                _celda_csv(log.usuario_username or 'Anónimo'),
                _celda_csv(log.get_accion_display()),
                _celda_csv(log.entidad),
                _celda_csv(log.entidad_id),
                _celda_csv(log.descripcion),
                _celda_csv(log.ip or ''),
                _celda_csv(log.user_agent),
                _celda_csv(json.dumps(log.datos or {}, ensure_ascii=False, default=str)),
            ]
        )
    return response


@rol_requerido(['ADMIN'])
def lista_auditoria(request):
    """Listado filtrable de registros de auditoría, con exportación CSV."""
    logs, filtros = _filtrar_auditoria(request)

    if request.GET.get('export') == 'csv':
        return _exportar_csv(logs)

    paginator = Paginator(logs, 30)
    page_obj = paginator.get_page(request.GET.get('page'))

    parametros = request.GET.copy()
    parametros.pop('export', None)
    parametros.pop('page', None)
    querystring = parametros.urlencode()
    if querystring:
        querystring += '&'

    contexto = {
        'page_obj': page_obj,
        'total_registros': paginator.count,
        'filtros': filtros,
        'querystring': querystring,
        'acciones': AuditLog.ACCIONES,
        'usuarios': AuditLog.objects.exclude(usuario_username='')
        .values_list('usuario_username', flat=True)
        .distinct()
        .order_by('usuario_username'),
        'entidades': AuditLog.objects.exclude(entidad='')
        .values_list('entidad', flat=True)
        .distinct()
        .order_by('entidad'),
    }
    return render(request, 'auditoria/lista.html', contexto)
