from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.db.models import Sum
from pasajes.models import Pasaje
from encomiendas.models import Encomienda
from flota.models import Salida
from .models import Alerta
from io import BytesIO
from django.http import HttpResponse
from django.shortcuts import redirect
from django.contrib import messages
from django.template.loader import get_template
from openpyxl import Workbook
from xhtml2pdf import pisa
from usuarios.decorators import rol_requerido
from flota.models import Agencia
from .models import CierreCaja

@login_required
def dashboard(request):
    hoy = timezone.localdate()

    pasajes_hoy = Pasaje.objects.filter(fecha_emision__date=hoy, estado='VENDIDO')
    total_pasajes_hoy = pasajes_hoy.count()
    ingresos_pasajes_hoy = pasajes_hoy.aggregate(total=Sum('precio'))['total'] or 0

    encomiendas_activas = Encomienda.objects.filter(activo=True).exclude(estado='ENTREGADA').count()
    ingresos_encomiendas_hoy = Encomienda.objects.filter(
        fecha_registro__date=hoy, activo=True
    ).aggregate(total=Sum('monto'))['total'] or 0

    proximas_salidas = Salida.objects.filter(
        estado='PROGRAMADA', activo=True
    ).select_related('ruta', 'bus', 'conductor').order_by('fecha_hora_salida')[:5]

    alertas = Alerta.objects.filter(leida=False)[:5]

    context = {
        'total_pasajes_hoy': total_pasajes_hoy,
        'ingresos_pasajes_hoy': ingresos_pasajes_hoy,
        'encomiendas_activas': encomiendas_activas,
        'ingresos_encomiendas_hoy': ingresos_encomiendas_hoy,
        'proximas_salidas': proximas_salidas,
        'alertas': alertas,
    }
    return render(request, 'dashboard.html', context)

@rol_requerido(['ADMIN', 'JEFE', 'BOLETERO', 'ENCOMIENDAS'])
def cierre_caja(request):
    hoy = timezone.localdate()
    agencia = request.user.agencia or Agencia.objects.filter(activo=True).first()

    # Calcular totales del usuario en el día
    pasajes_vendidos = Pasaje.objects.filter(
        vendedor=request.user, fecha_emision__date=hoy, estado='VENDIDO'
    ).aggregate(total=Sum('precio'))['total'] or 0

    pasajes_anulados = Pasaje.objects.filter(
        vendedor=request.user, fecha_emision__date=hoy, estado='ANULADO'
    ).aggregate(total=Sum('precio'))['total'] or 0

    encomiendas_hoy = Encomienda.objects.filter(
        encargado=request.user, fecha_registro__date=hoy, activo=True
    ).aggregate(total=Sum('monto'))['total'] or 0

    monto_neto = pasajes_vendidos + encomiendas_hoy

    if request.method == 'POST' and agencia:
        CierreCaja.objects.update_or_create(
            fecha=hoy,
            usuario=request.user,
            agencia=agencia,
            defaults={
                'total_pasajes': pasajes_vendidos,
                'total_encomiendas': encomiendas_hoy,
                'total_anulaciones': pasajes_anulados,
                'monto_neto': monto_neto,
                'observaciones': request.POST.get('observaciones', '').strip(),
            }
        )
        messages.success(request, f"Cierre de caja del {hoy.strftime('%d/%m/%Y')} registrado correctamente.")
        return redirect('finanzas:cierre_caja')

    cierres = CierreCaja.objects.select_related('usuario', 'agencia').all()[:20]
    return render(request, 'finanzas/cierre_caja.html', {
        'hoy': hoy,
        'agencia': agencia,
        'pasajes_vendidos': pasajes_vendidos,
        'pasajes_anulados': pasajes_anulados,
        'encomiendas_hoy': encomiendas_hoy,
        'monto_neto': monto_neto,
        'cierres': cierres,
    })


@rol_requerido(['ADMIN', 'JEFE'])
def reportes(request):
    fecha_inicio = request.GET.get('fecha_inicio', str(timezone.localdate()))
    fecha_fin = request.GET.get('fecha_fin', str(timezone.localdate()))

    pasajes = Pasaje.objects.filter(
        fecha_emision__date__range=[fecha_inicio, fecha_fin], estado='VENDIDO'
    ).select_related('salida__ruta__origen', 'salida__ruta__destino', 'vendedor')

    encomiendas = Encomienda.objects.filter(
        fecha_registro__date__range=[fecha_inicio, fecha_fin], activo=True
    ).select_related('ruta__origen', 'ruta__destino', 'encargado')

    total_pasajes = pasajes.aggregate(total=Sum('precio'))['total'] or 0
    total_encomiendas = encomiendas.aggregate(total=Sum('monto'))['total'] or 0

    export = request.GET.get('export')
    if export == 'excel':
        wb = Workbook()
        ws = wb.active
        ws.title = "Reporte General"
        ws.append(["Tipo", "Fecha", "Detalle / Ruta", "Cliente", "Usuario", "Monto (S/)"])
        for p in pasajes:
            ws.append(["Pasaje", p.fecha_emision.strftime("%d/%m/%Y %H:%M"), str(p.salida.ruta), p.pasajero_nombre, p.vendedor.username, float(p.precio)])
        for e in encomiendas:
            ws.append(["Encomienda", e.fecha_registro.strftime("%d/%m/%Y %H:%M"), f"{e.codigo_guia} ({e.ruta})", e.remitente_nombre, e.encargado.username, float(e.monto)])

        response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = f'attachment; filename="reporte_{fecha_inicio}_a_{fecha_fin}.xlsx"'
        wb.save(response)
        return response

    if export == 'pdf':
        template = get_template('finanzas/reporte_pdf.html')
        html = template.render({
            'fecha_inicio': fecha_inicio,
            'fecha_fin': fecha_fin,
            'pasajes': pasajes,
            'encomiendas': encomiendas,
            'total_pasajes': total_pasajes,
            'total_encomiendas': total_encomiendas,
            'total_general': total_pasajes + total_encomiendas,
        })
        result = BytesIO()
        pisa.CreatePDF(BytesIO(html.encode('UTF-8')), dest=result)
        response = HttpResponse(result.getvalue(), content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="reporte_{fecha_inicio}_a_{fecha_fin}.pdf"'
        return response

    return render(request, 'finanzas/reportes.html', {
        'fecha_inicio': fecha_inicio,
        'fecha_fin': fecha_fin,
        'pasajes': pasajes,
        'encomiendas': encomiendas,
        'total_pasajes': total_pasajes,
        'total_encomiendas': total_encomiendas,
        'total_general': total_pasajes + total_encomiendas,
    })