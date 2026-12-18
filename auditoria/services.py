"""
Servicios de auditoría: registro de eventos y utilidades de comparación.

El registro nunca debe interrumpir la operación de negocio: si falla la
escritura del log, se registra el error en el logger y se devuelve ``None``.
"""

import ipaddress
import logging
from datetime import date, datetime
from decimal import Decimal

from django.db.models import Model

from .models import AuditLog

logger = logging.getLogger('apps.auditoria')

ENTIDADES_POR_MODELO = {
    'flota.Agencia': 'Agencia',
    'flota.Ruta': 'Ruta',
    'flota.Bus': 'Bus',
    'flota.Asiento': 'Asiento',
    'flota.Conductor': 'Conductor',
    'flota.Salida': 'Salida',
    'pasajes.Pasaje': 'Pasaje',
    'encomiendas.Encomienda': 'Encomienda',
    'finanzas.CierreCaja': 'Cierre de caja',
    'finanzas.Alerta': 'Alerta',
    'usuarios.Usuario': 'Usuario',
}

CAMPOS_PRECIO_RUTA = ('precio_pasaje', 'tarifa_base_encomienda', 'tarifa_kg_encomienda')


def serializar_valor(valor):
    """Convierte valores de modelos a tipos compatibles con JSON y texto."""
    if valor is None or isinstance(valor, str | int | float | bool):
        return valor
    if isinstance(valor, Decimal):
        return str(valor)
    if isinstance(valor, datetime | date):
        return valor.isoformat()
    if isinstance(valor, Model):
        return valor.pk
    return str(valor)


def normalizar_datos(datos):
    """Normaliza recursivamente ``datos`` para guardarlos en un JSONField."""
    if datos is None:
        return {}
    if isinstance(datos, dict):
        return {str(clave): normalizar_datos(valor) for clave, valor in datos.items()}
    if isinstance(datos, list | tuple | set | frozenset):
        return [normalizar_datos(valor) for valor in datos]
    return serializar_valor(datos)


def snapshot(instancia, campos):
    """Extrae una copia serializable de los campos indicados de una instancia."""
    return {campo: serializar_valor(getattr(instancia, campo, None)) for campo in campos}


def calcular_cambios(antes, despues):
    """Devuelve solo los campos cuyo valor cambió, con su valor anterior y nuevo."""
    return {
        campo: {'antes': antes.get(campo), 'despues': valor}
        for campo, valor in despues.items()
        if antes.get(campo) != valor
    }


def resumen_cambios(cambios):
    """Lista los nombres de campos modificados para usar en descripciones."""
    return ', '.join(cambios.keys())


def etiqueta_entidad(instancia):
    """Nombre legible y consistente de la entidad de un modelo."""
    return ENTIDADES_POR_MODELO.get(instancia._meta.label, instancia._meta.object_name)


def obtener_ip(request):
    """Obtiene la IP del cliente (prioriza X-Real-IP fijado por Nginx y luego X-Forwarded-For)."""
    if request is None:
        return None
    candidata = request.META.get('HTTP_X_REAL_IP', '').strip()
    if not candidata:
        x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
        if x_forwarded_for:
            candidata = x_forwarded_for.split(',')[0].strip()
        else:
            candidata = request.META.get('REMOTE_ADDR', '').strip()
    if not candidata:
        return None
    try:
        return str(ipaddress.ip_address(candidata))
    except ValueError:
        return None


def registrar_auditoria(
    request=None,
    *,
    accion,
    entidad='',
    entidad_id='',
    descripcion='',
    datos=None,
    usuario=None,
    usuario_username=None,
):
    """
    Crea un registro de auditoría.

    - ``usuario`` permite indicar explícitamente el actor (p. ej. en logout,
      cuando ``request.user`` ya fue limpiado). Si se omite, se usa
      ``request.user`` cuando está autenticado.
    - ``usuario_username`` permite guardar el nombre intentado en un login
      fallido, donde no existe un usuario autenticado.
    - ``datos`` se serializa a JSON (Decimal, fechas, modelos, etc.).
    """
    try:
        actor = usuario
        if actor is None and request is not None:
            candidato = getattr(request, 'user', None)
            if candidato is not None and getattr(candidato, 'is_authenticated', False):
                actor = candidato
        if actor is not None and not getattr(actor, 'is_authenticated', False):
            actor = None

        username = usuario_username
        if username is None:
            username = actor.get_username() if actor is not None else ''

        entidad_texto = str(entidad or '')
        etiqueta_accion = dict(AuditLog.ACCIONES).get(accion, str(accion))
        descripcion_texto = descripcion or f'{etiqueta_accion} {entidad_texto}'.strip()

        user_agent = ''
        if request is not None:
            user_agent = request.META.get('HTTP_USER_AGENT', '')[:255]

        return AuditLog.objects.create(
            usuario=actor if actor is not None and getattr(actor, 'pk', None) is not None else None,
            usuario_username=str(username or '')[:150],
            accion=accion,
            entidad=entidad_texto[:50],
            entidad_id=str(entidad_id)[:50] if entidad_id not in (None, '') else '',
            descripcion=descripcion_texto[:255],
            datos=normalizar_datos(datos),
            ip=obtener_ip(request),
            user_agent=user_agent,
        )
    except Exception:
        logger.exception('No se pudo registrar el evento de auditoría (acción=%s)', accion)
        return None
