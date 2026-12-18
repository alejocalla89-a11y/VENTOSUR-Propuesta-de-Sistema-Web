"""
Proveedores de pago online (patrón Strategy).

- ``simulado``: checkout local para desarrollo y tests (no mueve dinero real).
- ``mercadopago``: Checkout Pro (preferencias + webhook firmado + verificación
  servidor-a-servidor con la API de Mercado Pago).
- ``ninguno``: deshabilita el pago online (solo reserva y pago en taquilla).
"""

import hashlib
import hmac
import json
import logging
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.urls import reverse

logger = logging.getLogger('apps.pagos')


class PagoOnlineError(Exception):
    """Error controlado al comunicarse con la pasarela de pago."""


class PagoOnlineDeshabilitado(PagoOnlineError):
    """El pago online no está habilitado en la configuración actual."""


def mapear_estado_mercadopago(status):
    """Traduce el estado de un pago de Mercado Pago a los estados internos."""
    status = (status or '').strip().lower()
    if status == 'approved':
        return 'APROBADO'
    if status == 'rejected':
        return 'RECHAZADO'
    if status == 'cancelled':
        return 'CANCELADO'
    if status in ('refunded', 'charged_back'):
        return 'REEMBOLSO_PENDIENTE'
    # pending, in_process, authorized y estados desconocidos quedan pendientes.
    return 'PENDIENTE'


class SimuladoProvider:
    """Pasarela de pruebas: redirige a una página local que simula el pago."""

    nombre = 'simulado'

    def crear_checkout(self, pago, request):
        url = reverse('pagos:simulado_checkout', args=[pago.referencia])
        return {'checkout_url': url, 'preference_id': ''}

    def consultar_pago(self, external_id):  # pragma: no cover - no se usa en simulado
        raise PagoOnlineError('El proveedor simulado no permite consultar pagos externos.')

    def validar_webhook(self, request):  # pragma: no cover - no se usa en simulado
        return None


class MercadoPagoProvider:
    """Integración con Mercado Pago Checkout Pro mediante su API REST."""

    nombre = 'mercadopago'
    api_base = 'https://api.mercadopago.com'

    def __init__(self):
        self.access_token = (getattr(settings, 'MERCADOPAGO_ACCESS_TOKEN', '') or '').strip()
        if not self.access_token:
            raise PagoOnlineError('Mercado Pago no está configurado (falta MERCADOPAGO_ACCESS_TOKEN).')
        self.timeout = int(getattr(settings, 'MERCADOPAGO_TIMEOUT', 15))

    def _request(self, method, path, data=None):
        url = f'{self.api_base}{path}'
        body = json.dumps(data).encode('utf-8') if data is not None else None
        req = Request(
            url,
            data=body,
            method=method,
            headers={
                'Authorization': f'Bearer {self.access_token}',
                'Content-Type': 'application/json',
                'Accept': 'application/json',
            },
        )
        try:
            with urlopen(req, timeout=self.timeout) as response:
                raw = response.read().decode('utf-8') or '{}'
                return json.loads(raw)
        except HTTPError as exc:
            detalle = ''
            try:
                detalle = exc.read().decode('utf-8')[:500]
            except Exception:  # pragma: no cover - lectura defensiva
                detalle = ''
            logger.warning('Mercado Pago respondió HTTP %s en %s: %s', exc.code, path, detalle)
            raise PagoOnlineError(f'La pasarela de pago respondió con error (HTTP {exc.code}).') from exc
        except (URLError, TimeoutError, OSError) as exc:
            logger.warning('No se pudo conectar con Mercado Pago en %s: %s', path, exc)
            raise PagoOnlineError('No se pudo conectar con la pasarela de pago. Inténtalo nuevamente.') from exc
        except (ValueError, UnicodeDecodeError) as exc:
            logger.warning('Respuesta inválida de Mercado Pago en %s: %s', path, exc)
            raise PagoOnlineError('La pasarela de pago devolvió una respuesta inválida.') from exc

    def crear_checkout(self, pago, request):
        pasaje = pago.pasaje
        retorno = request.build_absolute_uri(reverse('pagos:retorno'))
        success = f'{retorno}?ref={pago.referencia}&estado=exitoso'
        pending = f'{retorno}?ref={pago.referencia}&estado=pendiente'
        failure = f'{retorno}?ref={pago.referencia}&estado=fallido'

        body = {
            'items': [
                {
                    'id': str(pasaje.pk),
                    'title': f'Pasaje {pasaje.salida.ruta} - Asiento {pasaje.asiento.numero}',
                    'description': f'Reserva web {pasaje.codigo} - Salida {pasaje.salida.fecha_hora_salida:%d/%m/%Y %H:%M}',
                    'quantity': 1,
                    'currency_id': pago.moneda,
                    'unit_price': float(pago.monto),
                }
            ],
            'external_reference': pago.referencia,
            'statement_descriptor': 'VENTOSUR',
            'back_urls': {'success': success, 'pending': pending, 'failure': failure},
            'notification_url': request.build_absolute_uri(reverse('pagos:webhook')),
            'metadata': {
                'referencia': pago.referencia,
                'pasaje_id': pasaje.pk,
                'codigo': pasaje.codigo,
            },
        }
        if pasaje.pasajero_email:
            body['payer'] = {'email': pasaje.pasajero_email, 'name': pasaje.pasajero_nombre}
        if success.startswith('https://'):
            body['auto_return'] = 'approved'

        data = self._request('POST', '/checkout/preferences', body)
        if not isinstance(data, dict):  # pragma: no cover - respuesta defensiva
            raise PagoOnlineError('La pasarela de pago devolvió una respuesta inválida.')
        # Con credenciales de prueba de Mercado Pago conviene usar el sandbox.
        if self.access_token.startswith('TEST-'):
            checkout_url = data.get('sandbox_init_point') or data.get('init_point') or ''
        else:
            checkout_url = data.get('init_point') or data.get('sandbox_init_point') or ''
        if not checkout_url:
            raise PagoOnlineError('La pasarela de pago no devolvió la URL de checkout.')
        return {'checkout_url': checkout_url, 'preference_id': str(data.get('id') or '')}

    def consultar_pago(self, external_id):
        data = self._request('GET', f'/v1/payments/{external_id}')
        if not isinstance(data, dict):  # pragma: no cover - respuesta defensiva
            raise PagoOnlineError('La pasarela de pago devolvió una respuesta inválida.')
        payment_method = data.get('payment_method_id') or ''
        payment_type = data.get('payment_type_id') or ''
        metodo = payment_method or payment_type
        return {
            'estado': mapear_estado_mercadopago(data.get('status')),
            'referencia': str(data.get('external_reference') or ''),
            'monto': data.get('transaction_amount'),
            'moneda': str(data.get('currency_id') or ''),
            'metodo': metodo[:40],
            'external_id': str(data.get('id') or external_id),
            'payload': data,
        }

    def validar_webhook(self, request):
        """
        Valida la firma ``x-signature`` de Mercado Pago.

        Manifiesto oficial: ``id:<data.id>;request-id:<x-request-id>;ts:<ts>;``
        (request-id solo si viene en la petición) y HMAC-SHA256 con el secreto
        del webhook. Devuelve el ``data.id`` (ID de pago) o ``None``.
        """
        secret = (getattr(settings, 'MERCADOPAGO_WEBHOOK_SECRET', '') or '').strip()
        if not secret:
            logger.warning('Webhook de Mercado Pago recibido sin MERCADOPAGO_WEBHOOK_SECRET configurado.')
            return None

        signature = request.headers.get('x-signature') or request.META.get('HTTP_X_SIGNATURE', '')
        partes = {}
        for bloque in signature.split(','):
            if '=' in bloque:
                clave, valor = bloque.split('=', 1)
                partes[clave.strip()] = valor.strip()
        ts = partes.get('ts', '')
        v1 = partes.get('v1', '')
        request_id = request.headers.get('x-request-id') or request.META.get('HTTP_X_REQUEST_ID', '')

        data_id = request.GET.get('data.id') or ''
        if not data_id:
            try:
                body = json.loads(request.body.decode('utf-8') or '{}')
            except (ValueError, UnicodeDecodeError):
                body = {}
            if isinstance(body, dict):
                data_id = str((body.get('data') or {}).get('id') or '')
        if not (ts and v1 and data_id):
            return None

        manifiesto = f'id:{data_id};'
        if request_id:
            manifiesto += f'request-id:{request_id};'
        manifiesto += f'ts:{ts};'
        esperado = hmac.new(
            secret.encode('utf-8'),
            manifiesto.encode('utf-8'),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(esperado, v1.lower()):
            return None
        return str(data_id)


def nombre_proveedor_configurado():
    return (getattr(settings, 'PAGOS_PROVIDER', 'simulado') or 'ninguno').strip().lower()


def pagos_online_disponibles():
    """True si hay una pasarela de pago activa (distinta de ``ninguno``)."""
    return nombre_proveedor_configurado() not in ('ninguno', 'deshabilitado', '')


def obtener_proveedor(nombre=None):
    """Devuelve la instancia del proveedor configurado o lanza un error claro."""
    nombre = (nombre or nombre_proveedor_configurado()).strip().lower()
    if nombre == SimuladoProvider.nombre:
        return SimuladoProvider()
    if nombre == MercadoPagoProvider.nombre:
        return MercadoPagoProvider()
    if nombre in ('ninguno', 'deshabilitado', ''):
        raise PagoOnlineDeshabilitado('El pago en línea no está habilitado.')
    raise PagoOnlineError(f'Proveedor de pagos desconocido: {nombre}.')
