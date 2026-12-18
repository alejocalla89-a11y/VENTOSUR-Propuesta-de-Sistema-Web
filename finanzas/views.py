from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from flota.models import Agencia
from usuarios.decorators import ROLES_GESTION, ROLES_OPERATIVOS, rol_requerido

from .models import CierreCaja
from .services import (
    auditar_exportacion_reporte,
    calcular_totales_cierre,
    generar_excel_reporte,
    generar_pdf_reporte,
    obtener_datos_reporte,
    obtener_metricas_dashboard,
    registrar_cierre_caja,
)


@login_required
def dashboard(request):
    hoy = timezone.localdate()
    return render(request, 'dashboard.html', obtener_metricas_dashboard(hoy))


@rol_requerido(ROLES_OPERATIVOS)
def cierre_caja(request):
    hoy = timezone.localdate()
    agencia = request.user.agencia or Agencia.objects.filter(activo=True).first()
    totales = calcular_totales_cierre(request.user, hoy)

    if request.method == 'POST' and agencia:
        observaciones = request.POST.get('observaciones', '').strip()
        registrar_cierre_caja(
            request,
            usuario=request.user,
            agencia=agencia,
            fecha=hoy,
            totales=totales,
            observaciones=observaciones,
        )
        messages.success(request, f"Cierre de caja del {hoy.strftime('%d/%m/%Y')} registrado correctamente.")
        return redirect('finanzas:cierre_caja')

    cierres = CierreCaja.objects.select_related('usuario', 'agencia').all()[:20]
    return render(
        request,
        'finanzas/cierre_caja.html',
        {
            'hoy': hoy,
            'agencia': agencia,
            'cierres': cierres,
            **totales,
        },
    )


@rol_requerido(ROLES_GESTION)
def reportes(request):
    hoy = str(timezone.localdate())
    fecha_inicio = request.GET.get('fecha_inicio', hoy)
    fecha_fin = request.GET.get('fecha_fin', hoy)
    datos = obtener_datos_reporte(fecha_inicio, fecha_fin)

    export = request.GET.get('export')
    if export == 'excel':
        wb = generar_excel_reporte(datos['pasajes'], datos['encomiendas'])
        response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = f'attachment; filename="reporte_{fecha_inicio}_a_{fecha_fin}.xlsx"'
        wb.save(response)
        auditar_exportacion_reporte(request, 'excel', datos)
        return response

    if export == 'pdf':
        pdf_bytes = generar_pdf_reporte(datos)
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="reporte_{fecha_inicio}_a_{fecha_fin}.pdf"'
        auditar_exportacion_reporte(request, 'pdf', datos)
        return response

    return render(request, 'finanzas/reportes.html', datos)
