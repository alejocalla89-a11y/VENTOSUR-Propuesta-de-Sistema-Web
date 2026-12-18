"""
Servicios de dominio para el módulo de encomiendas.
"""

from decimal import Decimal, InvalidOperation

from auditoria.models import AuditLog
from auditoria.services import registrar_auditoria

from .models import Encomienda

FLUJO_ESTADOS = {
    'RECIBIDA': 'EN_TRANSITO',
    'EN_TRANSITO': 'EN_DESTINO',
    'EN_DESTINO': 'ENTREGADA',
}


def parsear_peso_positivo(valor):
    """Convierte ``valor`` a ``Decimal`` positivo o lanza ``ValueError``."""
    try:
        peso = Decimal(str(valor))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError('El peso debe ser un número mayor a 0.') from exc
    if peso <= 0:
        raise ValueError('El peso debe ser un número mayor a 0.')
    return peso


def buscar_encomienda_por_guia(codigo):
    """Busca una encomienda activa por su código de guía normalizado."""
    return (
        Encomienda.objects.select_related('ruta__origen', 'ruta__destino', 'salida')
        .filter(codigo_guia=codigo, activo=True)
        .first()
    )


def listar_encomiendas_activas(estado=''):
    """Devuelve encomiendas activas, opcionalmente filtradas por ``estado``."""
    qs = Encomienda.objects.filter(activo=True).select_related('ruta__origen', 'ruta__destino', 'salida', 'encargado')
    if estado:
        qs = qs.filter(estado=estado)
    return qs


def registrar_nueva_encomienda(request, *, ruta, salida, datos, peso, encargado):
    """Crea una encomienda y registra su entrada en auditoría."""
    enc = Encomienda.objects.create(
        ruta=ruta,
        salida=salida,
        remitente_dni=datos.get('remitente_dni', '').strip(),
        remitente_nombre=datos.get('remitente_nombre', '').strip(),
        destinatario_dni=datos.get('destinatario_dni', '').strip(),
        destinatario_nombre=datos.get('destinatario_nombre', '').strip(),
        destinatario_telefono=datos.get('destinatario_telefono', '').strip(),
        descripcion=datos.get('descripcion', '').strip(),
        peso_kg=peso,
        encargado=encargado,
    )
    registrar_auditoria(
        request,
        accion=AuditLog.ACCION_REGISTRAR_ENCOMIENDA,
        entidad='Encomienda',
        entidad_id=enc.pk,
        descripcion=(
            f'Encomienda {enc.codigo_guia} registrada ({enc.remitente_nombre} → '
            f'{enc.destinatario_nombre}, {peso} kg, S/ {enc.monto})'
        ),
        datos={
            'codigo_guia': enc.codigo_guia,
            'ruta': str(ruta),
            'salida_id': salida.pk if salida else None,
            'remitente_nombre': enc.remitente_nombre,
            'remitente_dni': enc.remitente_dni,
            'destinatario_nombre': enc.destinatario_nombre,
            'destinatario_dni': enc.destinatario_dni,
            'peso_kg': peso,
            'monto': enc.monto,
            'descripcion': enc.descripcion,
        },
    )
    return enc


def avanzar_estado_encomienda(request, enc):
    """Avanza al siguiente estado del flujo. Devuelve ``True`` si cambió."""
    siguiente = FLUJO_ESTADOS.get(enc.estado)
    if not siguiente:
        return False

    estado_anterior = enc.get_estado_display()
    enc.estado = siguiente
    enc.save()
    registrar_auditoria(
        request,
        accion=AuditLog.ACCION_AVANZAR_ENCOMIENDA,
        entidad='Encomienda',
        entidad_id=enc.pk,
        descripcion=(
            f'Encomienda {enc.codigo_guia}: estado cambiado de {estado_anterior} a {enc.get_estado_display()}'
        ),
        datos={
            'codigo_guia': enc.codigo_guia,
            'estado_anterior': estado_anterior,
            'estado_nuevo': enc.estado,
        },
    )
    return True


def dar_baja_encomienda(request, enc):
    """Aplica baja lógica a una encomienda y la registra en auditoría."""
    enc.activo = False
    enc.save()
    registrar_auditoria(
        request,
        accion=AuditLog.ACCION_BAJA_ENCOMIENDA,
        entidad='Encomienda',
        entidad_id=enc.pk,
        descripcion=f'Encomienda {enc.codigo_guia} dada de baja (estado: {enc.get_estado_display()})',
        datos={'codigo_guia': enc.codigo_guia, 'estado': enc.estado, 'activo': False},
    )
