"""
Servicios de dominio, métricas y exportación para el módulo de finanzas.
"""

from io import BytesIO

from django.db.models import Sum
from django.template.loader import get_template
from openpyxl import Workbook
from xhtml2pdf import pisa

from auditoria.models import AuditLog
from auditoria.services import registrar_auditoria
from encomiendas.models import Encomienda
from flota.models import Salida
from pasajes.models import Pasaje

from .models import Alerta, CierreCaja


def obtener_metricas_dashboard(fecha):
    """Calcula indicadores diarios, próximas salidas y alertas no leídas."""
    pasajes_hoy = Pasaje.objects.filter(fecha_emision__date=fecha, estado='VENDIDO')
    encomiendas_activas = Encomienda.objects.filter(activo=True).exclude(estado='ENTREGADA').count()
    ingresos_encomiendas_hoy = (
        Encomienda.objects.filter(fecha_registro__date=fecha, activo=True).aggregate(total=Sum('monto'))['total'] or 0
    )
    proximas_salidas = (
        Salida.objects.filter(estado='PROGRAMADA', activo=True)
        .select_related('ruta', 'bus', 'conductor')
        .order_by('fecha_hora_salida')[:5]
    )
    alertas = Alerta.objects.filter(leida=False)[:5]

    return {
        'total_pasajes_hoy': pasajes_hoy.count(),
        'ingresos_pasajes_hoy': pasajes_hoy.aggregate(total=Sum('precio'))['total'] or 0,
        'encomiendas_activas': encomiendas_activas,
        'ingresos_encomiendas_hoy': ingresos_encomiendas_hoy,
        'proximas_salidas': proximas_salidas,
        'alertas': alertas,
    }


def calcular_totales_cierre(usuario, fecha):
    """Calcula los totales del día para el cierre de caja de ``usuario``."""
    pasajes_vendidos = (
        Pasaje.objects.filter(vendedor=usuario, fecha_emision__date=fecha, estado='VENDIDO').aggregate(
            total=Sum('precio')
        )['total']
        or 0
    )
    pasajes_anulados = (
        Pasaje.objects.filter(vendedor=usuario, fecha_emision__date=fecha, estado='ANULADO').aggregate(
            total=Sum('precio')
        )['total']
        or 0
    )
    encomiendas_hoy = (
        Encomienda.objects.filter(encargado=usuario, fecha_registro__date=fecha, activo=True).aggregate(
            total=Sum('monto')
        )['total']
        or 0
    )
    return {
        'pasajes_vendidos': pasajes_vendidos,
        'pasajes_anulados': pasajes_anulados,
        'encomiendas_hoy': encomiendas_hoy,
        'monto_neto': pasajes_vendidos + encomiendas_hoy,
    }


def registrar_cierre_caja(request, *, usuario, agencia, fecha, totales, observaciones=''):
    """Crea o actualiza el cierre de caja diario y registra auditoría."""
    cierre, creado = CierreCaja.objects.update_or_create(
        fecha=fecha,
        usuario=usuario,
        agencia=agencia,
        defaults={
            'total_pasajes': totales['pasajes_vendidos'],
            'total_encomiendas': totales['encomiendas_hoy'],
            'total_anulaciones': totales['pasajes_anulados'],
            'monto_neto': totales['monto_neto'],
            'observaciones': observaciones,
        },
    )
    registrar_auditoria(
        request,
        accion=AuditLog.ACCION_CIERRE_CAJA,
        entidad='Cierre de caja',
        entidad_id=cierre.pk,
        descripcion=(
            f'Cierre de caja del {fecha.strftime("%d/%m/%Y")} '
            f'{"registrado" if creado else "actualizado"} '
            f'(pasajes S/ {totales["pasajes_vendidos"]}, '
            f'encomiendas S/ {totales["encomiendas_hoy"]}, '
            f'neto S/ {totales["monto_neto"]})'
        ),
        datos={
            'fecha': fecha,
            'agencia': str(agencia),
            'agencia_id': agencia.pk,
            'creado': creado,
            'total_pasajes': totales['pasajes_vendidos'],
            'total_encomiendas': totales['encomiendas_hoy'],
            'total_anulaciones': totales['pasajes_anulados'],
            'monto_neto': totales['monto_neto'],
            'observaciones': observaciones,
        },
    )
    return cierre, creado


def obtener_datos_reporte(fecha_inicio, fecha_fin):
    """Obtiene querysets y totales acumulados para el rango indicado."""
    pasajes = Pasaje.objects.filter(
        fecha_emision__date__range=[fecha_inicio, fecha_fin], estado='VENDIDO'
    ).select_related('salida__ruta__origen', 'salida__ruta__destino', 'vendedor')

    encomiendas = Encomienda.objects.filter(
        fecha_registro__date__range=[fecha_inicio, fecha_fin], activo=True
    ).select_related('ruta__origen', 'ruta__destino', 'encargado')

    total_pasajes = pasajes.aggregate(total=Sum('precio'))['total'] or 0
    total_encomiendas = encomiendas.aggregate(total=Sum('monto'))['total'] or 0

    return {
        'fecha_inicio': fecha_inicio,
        'fecha_fin': fecha_fin,
        'pasajes': pasajes,
        'encomiendas': encomiendas,
        'total_pasajes': total_pasajes,
        'total_encomiendas': total_encomiendas,
        'total_general': total_pasajes + total_encomiendas,
    }


def generar_excel_reporte(pasajes, encomiendas):
    """Construye el libro Excel (``Workbook``) del reporte general."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Reporte General'
    ws.append(['Tipo', 'Fecha', 'Detalle / Ruta', 'Cliente', 'Usuario', 'Monto (S/)'])
    for p in pasajes:
        ws.append(
            [
                'Pasaje',
                p.fecha_emision.strftime('%d/%m/%Y %H:%M'),
                str(p.salida.ruta),
                p.pasajero_nombre,
                p.vendedor.username if p.vendedor else 'Venta web',
                float(p.precio),
            ]
        )
    for e in encomiendas:
        ws.append(
            [
                'Encomienda',
                e.fecha_registro.strftime('%d/%m/%Y %H:%M'),
                f'{e.codigo_guia} ({e.ruta})',
                e.remitente_nombre,
                e.encargado.username,
                float(e.monto),
            ]
        )
    return wb


def generar_pdf_reporte(contexto):
    """Renderiza el reporte general a bytes PDF usando ``xhtml2pdf``."""
    html = get_template('finanzas/reporte_pdf.html').render(contexto)
    result = BytesIO()
    pisa.CreatePDF(BytesIO(html.encode('UTF-8')), dest=result)
    return result.getvalue()


def auditar_exportacion_reporte(request, formato, datos_reporte):
    """Registra en auditoría la exportación de un reporte en ``formato``."""
    fecha_inicio = datos_reporte['fecha_inicio']
    fecha_fin = datos_reporte['fecha_fin']
    etiqueta = 'Excel' if formato.lower() == 'excel' else formato.upper()
    registrar_auditoria(
        request,
        accion=AuditLog.ACCION_EXPORTAR_REPORTE,
        entidad='Reporte',
        descripcion=f'Reporte general exportado en {etiqueta} ({fecha_inicio} a {fecha_fin})',
        datos={
            'formato': formato.lower(),
            'fecha_inicio': fecha_inicio,
            'fecha_fin': fecha_fin,
            'pasajes': datos_reporte['pasajes'].count(),
            'encomiendas': datos_reporte['encomiendas'].count(),
            'total_pasajes': datos_reporte['total_pasajes'],
            'total_encomiendas': datos_reporte['total_encomiendas'],
        },
    )
