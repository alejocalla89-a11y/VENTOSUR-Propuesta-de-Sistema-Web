"""
Generación de códigos QR en SVG para reservas y boletos web.
"""

import qrcode
import qrcode.image.svg


def generar_qr_svg(texto):
    """
    Devuelve un código QR como SVG (cadena Unicode) para incrustarlo en HTML.

    No requiere archivos temporales ni Pillow: usa la fábrica SVG de ``qrcode``.
    """
    imagen = qrcode.make(
        texto,
        image_factory=qrcode.image.svg.SvgPathImage,
        box_size=10,
        border=2,
    )
    return imagen.to_string(encoding='unicode')
