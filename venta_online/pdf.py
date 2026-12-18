"""
Generación del boleto digital en PDF con código QR para venta online.

Usa ReportLab (ya requerido por xhtml2pdf) y Pillow para incrustar el QR como
imagen PNG en memoria, sin archivos temporales en disco.
"""

from io import BytesIO

import qrcode
from django.utils import timezone
from django.utils.html import escape
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from pasajes.services import enmascarar_dni

NAVY = colors.HexColor('#0b2545')
AZUL = colors.HexColor('#1d4ed8')
AZUL_CLARO = colors.HexColor('#bae6fd')
AMBAR = colors.HexColor('#f59e0b')
AMBAR_CLARO = colors.HexColor('#fde68a')
VERDE_FONDO = colors.HexColor('#ecfdf5')
VERDE_BORDE = colors.HexColor('#6ee7b7')
VERDE_TEXTO = colors.HexColor('#065f46')
GRIS = colors.HexColor('#64748b')
GRIS_FONDO = colors.HexColor('#f8fafd')
BORDE = colors.HexColor('#dce6f4')
TEXTO = colors.HexColor('#0b1f3a')


def _estilo(nombre, **opciones):
    base = {
        'fontName': 'Helvetica',
        'fontSize': 9.5,
        'leading': 12.5,
        'textColor': TEXTO,
    }
    base.update(opciones)
    return ParagraphStyle(nombre, **base)


S_BRAND = _estilo('tj_brand', fontName='Helvetica-Bold', fontSize=20, leading=23, textColor=colors.white)
S_BRAND_SUB = _estilo('tj_brand_sub', fontSize=8, leading=10, textColor=AZUL_CLARO)
S_HEADER_SMALL = _estilo(
    'tj_header_small', fontName='Helvetica-Bold', fontSize=7.5, leading=10, textColor=AMBAR_CLARO, alignment=TA_RIGHT
)
S_CODE = _estilo(
    'tj_code', fontName='Helvetica-Bold', fontSize=16, leading=19, textColor=colors.white, alignment=TA_RIGHT
)
S_ROUTE = _estilo('tj_route', fontName='Helvetica-Bold', fontSize=16, leading=19, textColor=NAVY)
S_ROUTE_SUB = _estilo('tj_route_sub', fontSize=8.5, leading=11, textColor=GRIS)
S_LABEL = _estilo('tj_label', fontName='Helvetica-Bold', fontSize=7.2, leading=10, textColor=GRIS)
S_VALUE = _estilo('tj_value', fontSize=9.5, leading=12)
S_VALUE_BOLD = _estilo('tj_value_bold', fontName='Helvetica-Bold', fontSize=9.5, leading=12)
S_QR_TITLE = _estilo(
    'tj_qr_title', fontName='Helvetica-Bold', fontSize=8.5, leading=11, alignment=TA_CENTER, textColor=TEXTO
)
S_QR_URL = _estilo('tj_qr_url', fontSize=7, leading=9, alignment=TA_CENTER, textColor=GRIS)
S_STATUS_LABEL = _estilo('tj_status_label', fontName='Helvetica-Bold', fontSize=7.2, leading=10, textColor=VERDE_TEXTO)
S_STATUS_VALUE = _estilo('tj_status_value', fontName='Helvetica-Bold', fontSize=9.5, leading=12, textColor=VERDE_TEXTO)
S_NOTE = _estilo('tj_note', fontSize=8, leading=11, textColor=GRIS)
S_FOOTER = _estilo('tj_footer', fontSize=7, leading=9.5, alignment=TA_CENTER, textColor=GRIS)


def generar_qr_png(texto, box_size=10, border=2):
    """Devuelve un código QR como PNG (bytes) para incrustarlo en el PDF."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=box_size,
        border=border,
    )
    qr.add_data(texto)
    qr.make(fit=True)
    imagen = qr.make_image(fill_color='#0b2545', back_color='white')
    salida = BytesIO()
    imagen.save(salida, kind='PNG')
    return salida.getvalue()


def _parrafo(valor, estilo):
    return Paragraph(escape('' if valor is None else str(valor)), estilo)


def generar_pdf_boleto(pasaje, url_verificacion, pago_aprobado=None):
    """
    Genera el boleto de viaje en PDF (bytes) con los datos del pasaje y su QR.

    Solo debe invocarse para pasajes confirmados (``VENDIDO``); la vista que lo
    expone pública se encarga de validar estado y canal.
    """
    salida = pasaje.salida
    ruta = salida.ruta
    origen = ruta.origen
    destino = ruta.destino
    fecha_salida = timezone.localtime(salida.fecha_hora_salida).strftime('%d/%m/%Y %H:%M')
    fecha_emision = timezone.localtime(pasaje.fecha_emision).strftime('%d/%m/%Y %H:%M')
    codigo = pasaje.codigo or f'#{pasaje.id}'

    if pago_aprobado:
        pago_texto = f'Pagado en línea ({pago_aprobado.get_proveedor_display()}) - Ref. {pago_aprobado.referencia}'
    else:
        pago_texto = 'Pago registrado en taquilla / agencia'

    pdf = BytesIO()
    documento = SimpleDocTemplate(
        pdf,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f'Boleto {codigo} - VentoSur',
        author='VentoSur',
        subject='Boleto de viaje - Venta online',
    )
    ancho = A4[0] - 36 * mm

    # Encabezado de marca + código
    encabezado = Table(
        [
            [
                [Paragraph('VentoSur', S_BRAND), Paragraph('Transporte Interprovincial', S_BRAND_SUB)],
                [Paragraph('BOLETO DE VIAJE', S_HEADER_SMALL), Paragraph(escape(codigo), S_CODE)],
            ]
        ],
        colWidths=[ancho - 62 * mm, 62 * mm],
    )
    encabezado.setStyle(
        TableStyle(
            [
                ('BACKGROUND', (0, 0), (-1, -1), NAVY),
                ('LINEBELOW', (0, 0), (-1, -1), 3, AMBAR),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LEFTPADDING', (0, 0), (0, 0), 14),
                ('RIGHTPADDING', (0, 0), (0, 0), 6),
                ('LEFTPADDING', (1, 0), (1, 0), 6),
                ('RIGHTPADDING', (1, 0), (1, 0), 14),
                ('TOPPADDING', (0, 0), (-1, -1), 11),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 11),
            ]
        )
    )

    # Columna izquierda: ruta y datos del viaje
    datos = [
        ('Pasajero', pasaje.pasajero_nombre, S_VALUE_BOLD),
        ('DNI', enmascarar_dni(pasaje.pasajero_dni), S_VALUE),
        ('Asiento', f'N° {pasaje.asiento.numero}', S_VALUE_BOLD),
        ('Bus', f'{salida.bus.modelo} ({salida.bus.placa})', S_VALUE),
        ('Fecha y hora', fecha_salida, S_VALUE_BOLD),
        ('Duración', f'{ruta.duracion_horas} horas', S_VALUE),
        ('Precio', f'S/ {pasaje.precio:.2f}', S_VALUE_BOLD),
        ('Embarque', f'{origen.nombre} - {origen.direccion}', S_VALUE),
        ('Destino', f'{destino.nombre} - {destino.direccion}', S_VALUE),
    ]
    filas_datos = [[_parrafo(etiqueta.upper(), S_LABEL), _parrafo(valor, estilo)] for etiqueta, valor, estilo in datos]
    tabla_datos = Table(filas_datos, colWidths=[27 * mm, 81 * mm])
    tabla_datos.setStyle(
        TableStyle(
            [
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('RIGHTPADDING', (0, 0), (-1, -1), 4),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                ('LINEBELOW', (0, 0), (-1, -2), 0.35, BORDE),
            ]
        )
    )

    columna_izquierda = [
        Paragraph(f'{escape(origen.ciudad)} a {escape(destino.ciudad)}', S_ROUTE),
        _parrafo(f'Ruta {origen.ciudad} - {destino.ciudad}', S_ROUTE_SUB),
        Spacer(1, 4 * mm),
        tabla_datos,
    ]

    # Columna derecha: QR + enlace de verificación
    qr_png = generar_qr_png(url_verificacion)
    qr_imagen = Image(BytesIO(qr_png), width=43 * mm, height=43 * mm)
    qr_caja = Table([[qr_imagen]], colWidths=[50 * mm])
    qr_caja.setStyle(
        TableStyle(
            [
                ('BOX', (0, 0), (-1, -1), 1, AZUL),
                ('BACKGROUND', (0, 0), (-1, -1), colors.white),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 3.5 * mm),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5 * mm),
            ]
        )
    )
    qr_caja.hAlign = 'CENTER'

    columna_derecha = [
        Paragraph('Escanea para verificar', S_QR_TITLE),
        Spacer(1, 2.5 * mm),
        qr_caja,
        Spacer(1, 2.5 * mm),
        _parrafo(url_verificacion, S_QR_URL),
    ]

    principal = Table([[columna_izquierda, columna_derecha]], colWidths=[ancho - 60 * mm, 60 * mm])
    principal.setStyle(
        TableStyle(
            [
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('BACKGROUND', (0, 0), (-1, -1), GRIS_FONDO),
                ('BOX', (0, 0), (-1, -1), 0.75, BORDE),
                ('LEFTPADDING', (0, 0), (0, 0), 12),
                ('RIGHTPADDING', (0, 0), (0, 0), 4),
                ('LEFTPADDING', (1, 0), (1, 0), 4),
                ('RIGHTPADDING', (1, 0), (1, 0), 8),
                ('TOPPADDING', (0, 0), (-1, -1), 12),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 12),
            ]
        )
    )

    # Estado del boleto y del pago
    estado = Table(
        [
            [
                [Paragraph('ESTADO', S_STATUS_LABEL), Paragraph('VENDIDO', S_STATUS_VALUE)],
                [Paragraph('PAGO', S_STATUS_LABEL), _parrafo(pago_texto, S_STATUS_VALUE)],
            ]
        ],
        colWidths=[45 * mm, ancho - 45 * mm],
    )
    estado.setStyle(
        TableStyle(
            [
                ('BACKGROUND', (0, 0), (-1, -1), VERDE_FONDO),
                ('BOX', (0, 0), (-1, -1), 0.75, VERDE_BORDE),
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('LEFTPADDING', (0, 0), (-1, -1), 10),
                ('RIGHTPADDING', (0, 0), (-1, -1), 10),
                ('TOPPADDING', (0, 0), (-1, -1), 8),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
            ]
        )
    )

    notas = [
        Paragraph(
            '- Preséntate en la agencia de embarque 30 minutos antes de la salida con tu DNI y este boleto '
            '(impreso o en tu celular).',
            S_NOTE,
        ),
        Paragraph(
            '- El código QR permite verificar la validez del boleto. No compartas tu código con terceros.',
            S_NOTE,
        ),
        Paragraph(
            '- Documento de viaje generado por VentoSur. No reemplaza a la boleta o factura electrónica.',
            S_NOTE,
        ),
    ]

    pie = Paragraph(
        f'Emitido el {escape(fecha_emision)} - Verificación pública: {escape(url_verificacion)}',
        S_FOOTER,
    )

    historia = [
        encabezado,
        Spacer(1, 7 * mm),
        principal,
        Spacer(1, 5 * mm),
        estado,
        Spacer(1, 7 * mm),
        *notas,
        Spacer(1, 8 * mm),
        pie,
    ]
    documento.build(historia)
    return pdf.getvalue()
