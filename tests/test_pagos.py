"""
Tests del paso 3 - Pagos online: modelo Pago, proveedores (simulado y
Mercado Pago), inicio de checkout, procesamiento idempotente, webhook firmado,
conciliación de retorno, vencimientos/reembolsos y visibilidad para staff.
"""

import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import pytest
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import Client, RequestFactory, override_settings
from django.urls import reverse
from django.utils import timezone

from auditoria.models import AuditLog
from pagos.models import Pago, generar_referencia_pago
from pagos.providers import (
    MercadoPagoProvider,
    PagoOnlineDeshabilitado,
    PagoOnlineError,
    SimuladoProvider,
    mapear_estado_mercadopago,
    obtener_proveedor,
    pagos_online_disponibles,
)
from pagos.services import coincide_monto, procesar_resultado_pago
from pasajes.models import Pasaje
from pasajes.services import crear_reserva_web

pytestmark = pytest.mark.django_db

SECRETO_WEBHOOK = 'secreto-webhook-test'


@pytest.fixture(autouse=True)
def _limpiar_cache():
    cache.clear()
    yield
    cache.clear()


def _asiento_libre(salida):
    ocupados = Pasaje.objects.filter(
        salida=salida,
        estado__in=['VENDIDO', 'RESERVADO'],
    ).values_list('asiento_id', flat=True)
    return salida.bus.asientos.exclude(id__in=ocupados).first()


def _crear_reserva_web(salida, **overrides):
    asiento = overrides.pop('asiento', None) or _asiento_libre(salida)
    datos = {
        'salida': salida,
        'asiento': asiento,
        'nombre': 'Rosa Quispe Mamani',
        'dni': '71234567',
        'telefono': '999888777',
        'email': 'rosa@example.com',
    }
    datos.update(overrides)
    return crear_reserva_web(**datos)


def _crear_pago(pasaje, **overrides):
    datos = {
        'pasaje': pasaje,
        'proveedor': Pago.PROVEEDOR_SIMULADO,
        'referencia': generar_referencia_pago(),
        'monto': pasaje.precio,
        'moneda': 'PEN',
        'estado': Pago.ESTADO_PENDIENTE,
    }
    datos.update(overrides)
    return Pago.objects.create(**datos)


def _url_iniciar(pasaje):
    return reverse('pagos:iniciar', args=[pasaje.codigo])


def _iniciar_pago_simulado(client, pasaje):
    resp = client.post(_url_iniciar(pasaje))
    assert resp.status_code == 302
    return Pago.objects.filter(pasaje=pasaje).order_by('-id').first(), resp


def _datos_mp(pago, **overrides):
    datos = {
        'estado': Pago.ESTADO_APROBADO,
        'referencia': pago.referencia,
        'monto': '45.00',
        'moneda': 'PEN',
        'metodo': 'visa',
        'external_id': '999001',
        'payload': {'id': 999001, 'status': 'approved'},
    }
    datos.update(overrides)
    return datos


def _firmar_mp(data_id, request_id='req-abc', ts='1700000000', secret=SECRETO_WEBHOOK):
    manifiesto = f'id:{data_id};'
    if request_id is not None:
        manifiesto += f'request-id:{request_id};'
    manifiesto += f'ts:{ts};'
    v1 = hmac.new(secret.encode('utf-8'), manifiesto.encode('utf-8'), hashlib.sha256).hexdigest()
    return f'ts={ts},v1={v1}'


class _RespuestaFake:
    def __init__(self, data):
        self._data = json.dumps(data).encode('utf-8')

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.fixture
def mp_settings(settings):
    settings.PAGOS_PROVIDER = 'mercadopago'
    settings.MERCADOPAGO_ACCESS_TOKEN = 'TEST-token-prueba'
    settings.MERCADOPAGO_WEBHOOK_SECRET = SECRETO_WEBHOOK
    return settings


# =============================================================================
# Modelo y propiedades
# =============================================================================


class TestModeloPago:
    def test_generar_referencia_formato_y_unicidad(self):
        ref1 = generar_referencia_pago()
        ref2 = generar_referencia_pago()
        assert re.fullmatch(r'PAGO-[0-9A-F]{20}', ref1)
        assert ref1 != ref2

    def test_pago_por_defecto(self, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje)
        assert pago.estado == Pago.ESTADO_PENDIENTE
        assert pago.moneda == 'PEN'
        assert pago.monto == Decimal('45.00')
        assert pago.aprobado is False
        assert pago.estado_badge == 'warning text-dark'
        assert pago.referencia in str(pago)
        assert 'PENDIENTE' in str(pago)

    def test_propiedades_ultimo_pago_y_pago_aprobado(self, salida):
        pasaje = _crear_reserva_web(salida)
        assert pasaje.ultimo_pago is None
        assert pasaje.pago_aprobado is None

        rechazado = _crear_pago(pasaje, estado=Pago.ESTADO_RECHAZADO)
        assert pasaje.ultimo_pago == rechazado
        assert pasaje.pago_aprobado is None

        aprobado = _crear_pago(pasaje, estado=Pago.ESTADO_APROBADO)
        assert pasaje.ultimo_pago == aprobado
        assert pasaje.pago_aprobado == aprobado

        pendiente = _crear_pago(pasaje, estado=Pago.ESTADO_PENDIENTE)
        assert pasaje.ultimo_pago == pendiente
        assert pasaje.pago_aprobado == aprobado

    def test_un_solo_pago_aprobado_por_pasaje(self, salida):
        pasaje = _crear_reserva_web(salida)
        _crear_pago(pasaje, estado=Pago.ESTADO_APROBADO)
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                _crear_pago(pasaje, estado=Pago.ESTADO_APROBADO)
        assert Pago.objects.filter(pasaje=pasaje, estado=Pago.ESTADO_APROBADO).count() == 1


# =============================================================================
# Proveedores
# =============================================================================


class TestProveedores:
    def test_simulado_por_defecto(self, settings):
        settings.PAGOS_PROVIDER = 'simulado'
        assert pagos_online_disponibles() is True
        assert isinstance(obtener_proveedor(), SimuladoProvider)

    def test_ninguno_deshabilitado(self, settings):
        settings.PAGOS_PROVIDER = 'ninguno'
        assert pagos_online_disponibles() is False
        with pytest.raises(PagoOnlineDeshabilitado):
            obtener_proveedor()

    def test_proveedor_desconocido(self, settings):
        settings.PAGOS_PROVIDER = 'inventado'
        assert pagos_online_disponibles() is True
        with pytest.raises(PagoOnlineError, match='desconocido'):
            obtener_proveedor()

    def test_mercadopago_sin_token(self, settings):
        settings.PAGOS_PROVIDER = 'mercadopago'
        settings.MERCADOPAGO_ACCESS_TOKEN = ''
        with pytest.raises(PagoOnlineError, match='MERCADOPAGO_ACCESS_TOKEN'):
            obtener_proveedor()

    def test_simulado_crear_checkout(self, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje)
        request = RequestFactory().get('/online/')
        resultado = SimuladoProvider().crear_checkout(pago, request)
        assert resultado['checkout_url'].endswith(reverse('pagos:simulado_checkout', args=[pago.referencia]))
        assert resultado['preference_id'] == ''

    def test_mapear_estados_mercadopago(self):
        assert mapear_estado_mercadopago('approved') == 'APROBADO'
        assert mapear_estado_mercadopago('rejected') == 'RECHAZADO'
        assert mapear_estado_mercadopago('cancelled') == 'CANCELADO'
        assert mapear_estado_mercadopago('pending') == 'PENDIENTE'
        assert mapear_estado_mercadopago('in_process') == 'PENDIENTE'
        assert mapear_estado_mercadopago('authorized') == 'PENDIENTE'
        assert mapear_estado_mercadopago('refunded') == 'REEMBOLSO_PENDIENTE'
        assert mapear_estado_mercadopago('charged_back') == 'REEMBOLSO_PENDIENTE'
        assert mapear_estado_mercadopago('') == 'PENDIENTE'

    @override_settings(
        PAGOS_PROVIDER='mercadopago',
        MERCADOPAGO_ACCESS_TOKEN='TEST-token-sandbox',
        MERCADOPAGO_WEBHOOK_SECRET=SECRETO_WEBHOOK,
    )
    def test_mercadopago_crear_checkout_sandbox(self, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        request = RequestFactory().get('/online/', secure=True)
        respuesta = {
            'id': 'PREF-123',
            'init_point': 'https://www.mercadopago.com.pe/checkout/v1/redirect?pref_id=PREF-123',
            'sandbox_init_point': 'https://sandbox.mercadopago.com.pe/checkout/v1/redirect?pref_id=PREF-123',
        }
        with patch('pagos.providers.urlopen', return_value=_RespuestaFake(respuesta)) as mock_urlopen:
            resultado = MercadoPagoProvider().crear_checkout(pago, request)

        assert resultado['preference_id'] == 'PREF-123'
        assert resultado['checkout_url'].startswith('https://sandbox.mercadopago.com.pe/')
        req = mock_urlopen.call_args[0][0]
        assert req.full_url == 'https://api.mercadopago.com/checkout/preferences'
        assert req.get_method() == 'POST'
        assert req.headers.get('Authorization') == 'Bearer TEST-token-sandbox'
        body = json.loads(req.data.decode('utf-8'))
        assert body['external_reference'] == pago.referencia
        assert body['items'][0]['unit_price'] == 45.0
        assert body['items'][0]['currency_id'] == 'PEN'
        assert body['items'][0]['quantity'] == 1
        assert body['notification_url'].endswith(reverse('pagos:webhook'))
        assert pago.referencia in body['back_urls']['success']
        assert body['auto_return'] == 'approved'
        assert body['payer'] == {'email': 'rosa@example.com', 'name': 'Rosa Quispe Mamani'}
        assert mock_urlopen.call_args.kwargs['timeout'] == 15

    @override_settings(
        PAGOS_PROVIDER='mercadopago',
        MERCADOPAGO_ACCESS_TOKEN='APP-123456',
        MERCADOPAGO_WEBHOOK_SECRET=SECRETO_WEBHOOK,
    )
    def test_mercadopago_crear_checkout_produccion(self, salida):
        pasaje = _crear_reserva_web(salida, email='')
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        request = RequestFactory().get('/online/', secure=False)
        respuesta = {
            'id': 'PREF-456',
            'init_point': 'https://www.mercadopago.com.pe/checkout/v1/redirect?pref_id=PREF-456',
            'sandbox_init_point': 'https://sandbox.mercadopago.com.pe/checkout/v1/redirect?pref_id=PREF-456',
        }
        with patch('pagos.providers.urlopen', return_value=_RespuestaFake(respuesta)) as mock_urlopen:
            resultado = MercadoPagoProvider().crear_checkout(pago, request)

        assert resultado['checkout_url'].startswith('https://www.mercadopago.com.pe/')
        body = json.loads(mock_urlopen.call_args[0][0].data.decode('utf-8'))
        assert 'payer' not in body
        assert 'auto_return' not in body  # sin HTTPS no se activa auto_return

    @override_settings(PAGOS_PROVIDER='mercadopago', MERCADOPAGO_ACCESS_TOKEN='APP-123')
    def test_mercadopago_error_http(self, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        request = RequestFactory().get('/online/')
        error = HTTPError('https://api.mercadopago.com/x', 500, 'error', {}, BytesIO(b'{"message":"boom"}'))
        with patch('pagos.providers.urlopen', side_effect=error):
            with pytest.raises(PagoOnlineError, match='HTTP 500'):
                MercadoPagoProvider().crear_checkout(pago, request)

    @override_settings(PAGOS_PROVIDER='mercadopago', MERCADOPAGO_ACCESS_TOKEN='APP-123')
    def test_mercadopago_error_red(self, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        request = RequestFactory().get('/online/')
        with patch('pagos.providers.urlopen', side_effect=URLError('sin red')):
            with pytest.raises(PagoOnlineError, match='No se pudo conectar'):
                MercadoPagoProvider().crear_checkout(pago, request)

    @override_settings(PAGOS_PROVIDER='mercadopago', MERCADOPAGO_ACCESS_TOKEN='APP-123')
    def test_mercadopago_respuesta_sin_url(self, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        request = RequestFactory().get('/online/')
        with patch('pagos.providers.urlopen', return_value=_RespuestaFake({'id': 'PREF'})):
            with pytest.raises(PagoOnlineError, match='URL de checkout'):
                MercadoPagoProvider().crear_checkout(pago, request)

    @override_settings(
        PAGOS_PROVIDER='mercadopago',
        MERCADOPAGO_ACCESS_TOKEN='APP-123',
        MERCADOPAGO_WEBHOOK_SECRET=SECRETO_WEBHOOK,
    )
    def test_mercadopago_consultar_pago(self):
        respuesta = {
            'id': 555,
            'status': 'approved',
            'external_reference': 'PAGO-ABC',
            'transaction_amount': 45.0,
            'currency_id': 'PEN',
            'payment_method_id': 'visa',
            'payment_type_id': 'credit_card',
        }
        with patch('pagos.providers.urlopen', return_value=_RespuestaFake(respuesta)) as mock_urlopen:
            datos = MercadoPagoProvider().consultar_pago('555')

        assert datos['estado'] == 'APROBADO'
        assert datos['referencia'] == 'PAGO-ABC'
        assert datos['monto'] == 45.0
        assert datos['moneda'] == 'PEN'
        assert datos['metodo'] == 'visa'
        assert datos['external_id'] == '555'
        assert datos['payload'] == respuesta
        req = mock_urlopen.call_args[0][0]
        assert req.full_url == 'https://api.mercadopago.com/v1/payments/555'
        assert req.get_method() == 'GET'

    @override_settings(PAGOS_PROVIDER='mercadopago', MERCADOPAGO_WEBHOOK_SECRET=SECRETO_WEBHOOK)
    def test_validar_webhook_valido_query_y_body(self):
        provider = MercadoPagoProvider.__new__(MercadoPagoProvider)  # sin token no se usa aquí
        factory = RequestFactory()

        req = factory.post(
            '/online/pagos/webhook/?data.id=12345',
            data='{}',
            content_type='application/json',
            HTTP_X_SIGNATURE=_firmar_mp('12345'),
            HTTP_X_REQUEST_ID='req-abc',
        )
        assert provider.validar_webhook(req) == '12345'

        body = json.dumps({'type': 'payment', 'data': {'id': 67890}})
        req2 = factory.post(
            '/online/pagos/webhook/',
            data=body,
            content_type='application/json',
            HTTP_X_SIGNATURE=_firmar_mp('67890', request_id='req-2'),
            HTTP_X_REQUEST_ID='req-2',
        )
        assert provider.validar_webhook(req2) == '67890'

        req3 = factory.post(
            '/online/pagos/webhook/?data.id=12345',
            data='{}',
            content_type='application/json',
            HTTP_X_SIGNATURE=_firmar_mp('12345', request_id=None),
        )
        assert provider.validar_webhook(req3) == '12345'

    @override_settings(PAGOS_PROVIDER='mercadopago', MERCADOPAGO_WEBHOOK_SECRET=SECRETO_WEBHOOK)
    def test_validar_webhook_invalido_o_incompleto(self):
        provider = MercadoPagoProvider.__new__(MercadoPagoProvider)
        factory = RequestFactory()

        firma_mala = _firmar_mp('12345', secret='otro-secreto')
        req = factory.post(
            '/online/pagos/webhook/?data.id=12345',
            data='{}',
            content_type='application/json',
            HTTP_X_SIGNATURE=firma_mala,
            HTTP_X_REQUEST_ID='req-abc',
        )
        assert provider.validar_webhook(req) is None

        req_sin_firma = factory.post(
            '/online/pagos/webhook/?data.id=12345',
            data='{}',
            content_type='application/json',
        )
        assert provider.validar_webhook(req_sin_firma) is None

        req_sin_id = factory.post(
            '/online/pagos/webhook/',
            data='{}',
            content_type='application/json',
            HTTP_X_SIGNATURE=_firmar_mp('12345'),
        )
        assert provider.validar_webhook(req_sin_id) is None

    @override_settings(PAGOS_PROVIDER='mercadopago', MERCADOPAGO_WEBHOOK_SECRET='')
    def test_validar_webhook_sin_secreto(self):
        provider = MercadoPagoProvider.__new__(MercadoPagoProvider)
        req = RequestFactory().post(
            '/online/pagos/webhook/?data.id=12345',
            data='{}',
            content_type='application/json',
            HTTP_X_SIGNATURE=_firmar_mp('12345'),
            HTTP_X_REQUEST_ID='req-abc',
        )
        assert provider.validar_webhook(req) is None


# =============================================================================
# Flujo con pasarela simulada
# =============================================================================


class TestFlujoSimulado:
    def test_confirmacion_muestra_boton_pagar(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        resp = client.get(reverse('venta_online:detalle_reserva', args=[pasaje.codigo]))
        html = resp.content.decode('utf-8')
        assert resp.status_code == 200
        assert 'Pagar S/ 45,00 en línea' in html
        assert _url_iniciar(pasaje) in html
        assert 'Pasarela en modo de pruebas' in html

    @override_settings(PAGOS_PROVIDER='ninguno')
    def test_confirmacion_oculta_boton_si_deshabilitado(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        resp = client.get(reverse('venta_online:detalle_reserva', args=[pasaje.codigo]))
        html = resp.content.decode('utf-8')
        assert resp.status_code == 200
        assert _url_iniciar(pasaje) not in html
        assert '/online/pagos/reserva/' not in html
        assert 'Pagar S/ 45,00 en línea' not in html

    def test_confirmacion_oculta_boton_si_vendido(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        Pasaje.objects.filter(pk=pasaje.pk).update(estado='VENDIDO', fecha_limite_reserva=None)
        resp = client.get(reverse('venta_online:detalle_reserva', args=[pasaje.codigo]))
        html = resp.content.decode('utf-8')
        assert '/online/pagos/reserva/' not in html
        assert '¡Boleto confirmado!' in html

    def test_iniciar_get_no_permitido(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        resp = client.get(_url_iniciar(pasaje))
        assert resp.status_code == 405
        assert not Pago.objects.exists()

    def test_iniciar_crea_pago_y_redirige_simulado(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        resp = client.post(_url_iniciar(pasaje))
        assert resp.status_code == 302
        pago = Pago.objects.get(pasaje=pasaje)
        assert pago.estado == Pago.ESTADO_PENDIENTE
        assert pago.proveedor == Pago.PROVEEDOR_SIMULADO
        assert pago.monto == Decimal('45.00')
        assert pago.moneda == 'PEN'
        assert pago.referencia.startswith('PAGO-')
        assert resp.url == reverse('pagos:simulado_checkout', args=[pago.referencia])

        log = AuditLog.objects.get(accion=AuditLog.ACCION_PAGO_INICIADO)
        assert log.usuario is None
        assert log.usuario_username == 'venta-web'
        assert log.entidad == 'Pago'
        assert log.entidad_id == str(pago.pk)
        assert log.datos['referencia'] == pago.referencia
        assert log.datos['proveedor'] == 'simulado'
        assert log.datos['codigo'] == pasaje.codigo
        assert log.datos['monto'] == '45.00'

    def test_iniciar_requiere_csrf(self, salida):
        pasaje = _crear_reserva_web(salida)
        cliente = Client(enforce_csrf_checks=True)
        resp = cliente.post(_url_iniciar(pasaje))
        assert resp.status_code == 403
        assert not Pago.objects.exists()

    def test_iniciar_reserva_vencida_no_crea_pago(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        Pasaje.objects.filter(pk=pasaje.pk).update(fecha_limite_reserva=timezone.now() - timedelta(minutes=2))
        resp = client.post(_url_iniciar(pasaje))
        assert resp.status_code == 302
        assert resp.url == reverse('venta_online:detalle_reserva', args=[pasaje.codigo])
        pasaje.refresh_from_db()
        assert pasaje.estado == 'ANULADO'
        assert not Pago.objects.exists()

    def test_iniciar_pasaje_ya_vendido_no_crea_pago(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        Pasaje.objects.filter(pk=pasaje.pk).update(estado='VENDIDO', fecha_limite_reserva=None)
        resp = client.post(_url_iniciar(pasaje))
        assert resp.status_code == 302
        assert resp.url == reverse('venta_online:detalle_reserva', args=[pasaje.codigo])
        assert not Pago.objects.exists()

    @override_settings(PAGOS_PROVIDER='ninguno')
    def test_iniciar_deshabilitado(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        resp = client.post(_url_iniciar(pasaje))
        assert resp.status_code == 302
        assert not Pago.objects.exists()

    def test_iniciar_error_proveedor_deja_pago_cancelado(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        with patch.object(SimuladoProvider, 'crear_checkout', side_effect=PagoOnlineError('pasarela caída')):
            resp = client.post(_url_iniciar(pasaje))
        assert resp.status_code == 302
        assert resp.url == reverse('venta_online:detalle_reserva', args=[pasaje.codigo])
        pago = Pago.objects.get(pasaje=pasaje)
        assert pago.estado == Pago.ESTADO_CANCELADO
        assert 'pasarela caída' in pago.observacion
        assert not AuditLog.objects.filter(accion=AuditLog.ACCION_PAGO_INICIADO).exists()

    def test_checkout_simulado_muestra_datos(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        pago, _ = _iniciar_pago_simulado(client, pasaje)
        resp = client.get(reverse('pagos:simulado_checkout', args=[pago.referencia]))
        html = resp.content.decode('utf-8')
        assert resp.status_code == 200
        assert 'Pasarela simulada' in html
        assert pago.referencia in html
        assert pasaje.codigo in html
        assert 'S/ 45,00' in html
        assert '71****67' in html
        assert '71234567' not in html
        assert 'value="aprobar"' in html
        assert 'value="rechazar"' in html
        assert 'csrfmiddlewaretoken' in html
        assert 'public-site' in html
        assert 'Comprar Pasajes' in html
        assert f'href="{reverse("login")}"' not in html
        assert 'Cierre de Caja' not in html

    def test_checkout_simulado_404_si_proveedor_no_es_simulado(self, client, settings, salida):
        pasaje = _crear_reserva_web(salida)
        pago, _ = _iniciar_pago_simulado(client, pasaje)
        settings.PAGOS_PROVIDER = 'ninguno'
        resp = client.get(reverse('pagos:simulado_checkout', args=[pago.referencia]))
        assert resp.status_code == 404

    def test_checkout_simulado_get_no_muestra_si_reserva_vencida(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        pago, _ = _iniciar_pago_simulado(client, pasaje)
        Pasaje.objects.filter(pk=pasaje.pk).update(fecha_limite_reserva=timezone.now() - timedelta(minutes=1))
        resp = client.get(reverse('pagos:simulado_checkout', args=[pago.referencia]))
        assert resp.status_code == 302
        assert resp.url == reverse('venta_online:detalle_reserva', args=[pasaje.codigo])
        pasaje.refresh_from_db()
        assert pasaje.estado == 'ANULADO'

    def test_aprobar_pago_confirma_pasaje(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        pago, _ = _iniciar_pago_simulado(client, pasaje)

        resp = client.post(
            reverse('pagos:simulado_checkout', args=[pago.referencia]),
            {'accion': 'aprobar'},
        )
        assert resp.status_code == 302
        assert resp.url == reverse('venta_online:detalle_reserva', args=[pasaje.codigo])

        pago.refresh_from_db()
        pasaje.refresh_from_db()
        assert pago.estado == Pago.ESTADO_APROBADO
        assert pago.external_id.startswith('SIM-')
        assert pago.metodo == 'simulado'
        assert pago.fecha_pago is not None
        assert pasaje.estado == 'VENDIDO'
        assert pasaje.fecha_limite_reserva is None

        log = AuditLog.objects.get(accion=AuditLog.ACCION_PAGO_CONFIRMADO)
        assert log.usuario_username == 'venta-web'
        assert log.entidad == 'Pago'
        assert log.entidad_id == str(pago.pk)
        assert log.datos['estado_pago'] == 'APROBADO'
        assert log.datos['referencia'] == pago.referencia
        assert log.datos['codigo'] == pasaje.codigo
        assert log.datos['monto'] == '45.00'

        resp = client.get(reverse('venta_online:detalle_reserva', args=[pasaje.codigo]))
        html = resp.content.decode('utf-8')
        assert '¡Boleto confirmado!' in html
        assert 'Pagado en línea' in html
        assert 'Pago en línea aprobado con Simulado (pruebas)' in html
        assert '/online/pagos/reserva/' not in html
        assert 'Pagar S/ 45,00 en línea' not in html

        resp = client.get(reverse('venta_online:ticket', args=[pasaje.codigo]))
        assert 'Pagado en línea (Simulado (pruebas))' in resp.content.decode('utf-8')

    def test_rechazar_pago_mantiene_reserva_y_permite_reintentar(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        pago, _ = _iniciar_pago_simulado(client, pasaje)

        resp = client.post(
            reverse('pagos:simulado_checkout', args=[pago.referencia]),
            {'accion': 'rechazar'},
        )
        assert resp.status_code == 302
        pago.refresh_from_db()
        pasaje.refresh_from_db()
        assert pago.estado == Pago.ESTADO_RECHAZADO
        assert pago.observacion
        assert pasaje.estado == 'RESERVADO'
        assert AuditLog.objects.filter(accion=AuditLog.ACCION_PAGO_RECHAZADO, usuario_username='venta-web').exists()

        resp = client.get(reverse('venta_online:detalle_reserva', args=[pasaje.codigo]))
        html = resp.content.decode('utf-8')
        assert 'Pago en línea rechazado' in html
        assert 'Pagar S/ 45,00 en línea' in html

        segundo, _ = _iniciar_pago_simulado(client, pasaje)
        assert segundo.pk != pago.pk
        resp = client.post(
            reverse('pagos:simulado_checkout', args=[segundo.referencia]),
            {'accion': 'aprobar'},
        )
        assert resp.status_code == 302
        pasaje.refresh_from_db()
        assert pasaje.estado == 'VENDIDO'
        assert Pago.objects.filter(pasaje=pasaje).count() == 2
        assert Pago.objects.filter(pasaje=pasaje, estado=Pago.ESTADO_APROBADO).count() == 1
        assert Pago.objects.get(pk=pago.pk).estado == Pago.ESTADO_RECHAZADO

    def test_checkout_simulado_pago_ya_procesado_es_idempotente(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        pago, _ = _iniciar_pago_simulado(client, pasaje)
        url = reverse('pagos:simulado_checkout', args=[pago.referencia])
        client.post(url, {'accion': 'aprobar'})
        assert AuditLog.objects.filter(accion=AuditLog.ACCION_PAGO_CONFIRMADO).count() == 1

        resp = client.get(url)
        assert resp.status_code == 302
        assert resp.url == reverse('venta_online:detalle_reserva', args=[pasaje.codigo])

        resp = client.post(url, {'accion': 'aprobar'})
        assert resp.status_code == 302
        assert AuditLog.objects.filter(accion=AuditLog.ACCION_PAGO_CONFIRMADO).count() == 1
        pago.refresh_from_db()
        assert pago.estado == Pago.ESTADO_APROBADO

    def test_checkout_simulado_accion_invalida(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        pago, _ = _iniciar_pago_simulado(client, pasaje)
        resp = client.post(reverse('pagos:simulado_checkout', args=[pago.referencia]), {'accion': 'otra'})
        assert resp.status_code == 302
        pago.refresh_from_db()
        assert pago.estado == Pago.ESTADO_PENDIENTE

    def test_idempotencia_procesar_resultado(self, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje)

        pago1, cambio1, evento1 = procesar_resultado_pago(
            pago.pk, estado=Pago.ESTADO_APROBADO, external_id='EXT-1', metodo='tarjeta'
        )
        assert cambio1 is True
        assert evento1 == AuditLog.ACCION_PAGO_CONFIRMADO
        assert pago1.estado == Pago.ESTADO_APROBADO
        assert AuditLog.objects.filter(accion=AuditLog.ACCION_PAGO_CONFIRMADO).count() == 1

        pago2, cambio2, evento2 = procesar_resultado_pago(
            pago.pk, estado=Pago.ESTADO_APROBADO, external_id='EXT-1', metodo='tarjeta'
        )
        assert cambio2 is False
        assert evento2 == ''
        assert pago2.estado == Pago.ESTADO_APROBADO
        assert AuditLog.objects.filter(accion=AuditLog.ACCION_PAGO_CONFIRMADO).count() == 1

        # Un rechazo posterior no revierte un pago ya aprobado.
        pago3, cambio3, _ = procesar_resultado_pago(pago.pk, estado=Pago.ESTADO_RECHAZADO)
        assert cambio3 is False
        assert pago3.estado == Pago.ESTADO_APROBADO
        assert AuditLog.objects.filter(accion=AuditLog.ACCION_PAGO_RECHAZADO).count() == 0

    def test_procesar_resultado_estado_invalido(self, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje)
        with pytest.raises(ValueError):
            procesar_resultado_pago(pago.pk, estado='INVENTADO')

    def test_procesar_pendiente_actualiza_metadata(self, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje)
        pago, cambio, evento = procesar_resultado_pago(
            pago.pk,
            estado=Pago.ESTADO_PENDIENTE,
            external_id='EXT-P',
            metodo='pse',
            payload={'status': 'pending'},
        )
        assert cambio is False
        assert evento == ''
        assert pago.estado == Pago.ESTADO_PENDIENTE
        assert pago.external_id == 'EXT-P'
        assert pago.metodo == 'pse'
        assert pago.payload == {'status': 'pending'}

    def test_aprobar_pago_con_reserva_vencida_genera_reembolso(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        pago, _ = _iniciar_pago_simulado(client, pasaje)
        Pasaje.objects.filter(pk=pasaje.pk).update(fecha_limite_reserva=timezone.now() - timedelta(minutes=1))

        resp = client.post(reverse('pagos:simulado_checkout', args=[pago.referencia]), {'accion': 'aprobar'})
        assert resp.status_code == 302
        pago.refresh_from_db()
        pasaje.refresh_from_db()
        assert pago.estado == Pago.ESTADO_REEMBOLSO_PENDIENTE
        assert pago.fecha_pago is not None
        assert 'reembolso' in pago.observacion.lower()
        assert pasaje.estado == 'ANULADO'
        assert 'reembolso' in pasaje.observacion.lower()
        assert AuditLog.objects.filter(accion=AuditLog.ACCION_PAGO_OBSERVADO).exists()
        assert not AuditLog.objects.filter(accion=AuditLog.ACCION_PAGO_CONFIRMADO).exists()

        resp = client.get(reverse('venta_online:detalle_reserva', args=[pasaje.codigo]))
        html = resp.content.decode('utf-8')
        assert 'Recibimos un pago en línea' in html
        assert 'coordinar el reembolso' in html

    def test_aprobar_pago_de_pasaje_vendido_en_taquilla_genera_reembolso(self, authenticated_client, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje)
        resp = authenticated_client.get(reverse('pasajes:confirmar_reserva', args=[pasaje.pk]))
        assert resp.status_code == 302
        pasaje.refresh_from_db()
        assert pasaje.estado == 'VENDIDO'
        pago.refresh_from_db()
        assert pago.estado == Pago.ESTADO_CANCELADO
        assert 'taquilla' in pago.observacion.lower()

        pago, cambio, evento = procesar_resultado_pago(
            pago.pk,
            estado=Pago.ESTADO_APROBADO,
            external_id='EXT-TARDE',
            metodo='visa',
            usuario_username='pasarela',
        )
        assert cambio is True
        assert evento == AuditLog.ACCION_PAGO_OBSERVADO
        assert pago.estado == Pago.ESTADO_REEMBOLSO_PENDIENTE
        assert 'reembolso' in pago.observacion.lower()
        pasaje.refresh_from_db()
        assert pasaje.estado == 'VENDIDO'
        assert 'reembolso' in pasaje.observacion.lower()

    def test_pago_aprobado_duplicado_genera_reembolso(self, salida):
        pasaje = _crear_reserva_web(salida)
        primero = _crear_pago(pasaje)
        primero, _, _ = procesar_resultado_pago(primero.pk, estado=Pago.ESTADO_APROBADO, external_id='EXT-1')
        assert primero.estado == Pago.ESTADO_APROBADO

        segundo = _crear_pago(pasaje)
        segundo, cambio, evento = procesar_resultado_pago(segundo.pk, estado=Pago.ESTADO_APROBADO, external_id='EXT-2')
        assert cambio is True
        assert evento == AuditLog.ACCION_PAGO_OBSERVADO
        assert segundo.estado == Pago.ESTADO_REEMBOLSO_PENDIENTE
        primero.refresh_from_db()
        assert primero.estado == Pago.ESTADO_APROBADO
        pasaje.refresh_from_db()
        assert pasaje.estado == 'VENDIDO'
        assert 'reembolso' in pasaje.observacion.lower()

    def test_retorno_sin_referencia_redirige_consulta(self, client):
        resp = client.get(reverse('pagos:retorno'))
        assert resp.status_code == 302
        assert resp.url == reverse('venta_online:consulta')

    def test_retorno_referencia_inexistente(self, client):
        resp = client.get(reverse('pagos:retorno'), {'ref': 'PAGO-NOEXISTE'})
        assert resp.status_code == 302
        assert resp.url == reverse('venta_online:consulta')

    def test_retorno_simulado_redirige_sin_cambiar_estado(self, client, salida):
        pasaje = _crear_reserva_web(salida)
        pago, _ = _iniciar_pago_simulado(client, pasaje)
        resp = client.get(reverse('pagos:retorno'), {'ref': pago.referencia, 'estado': 'exitoso'})
        assert resp.status_code == 302
        assert resp.url == reverse('venta_online:detalle_reserva', args=[pasaje.codigo])
        pago.refresh_from_db()
        assert pago.estado == Pago.ESTADO_PENDIENTE
        pasaje.refresh_from_db()
        assert pasaje.estado == 'RESERVADO'

    def test_coincide_monto(self, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje)
        assert coincide_monto(pago, {'monto': '45.00', 'moneda': 'PEN'}) is True
        assert coincide_monto(pago, {'monto': 45.0, 'moneda': 'pen'}) is True
        assert coincide_monto(pago, {'monto': '45.01', 'moneda': 'PEN'}) is False
        assert coincide_monto(pago, {'monto': '45.00', 'moneda': 'USD'}) is False
        assert coincide_monto(pago, {'monto': None, 'moneda': 'PEN'}) is False

    def test_staff_lista_muestra_pagado_en_linea(self, client, authenticated_client, salida):
        pasaje = _crear_reserva_web(salida)
        resp = authenticated_client.get(reverse('pasajes:lista_pasajes'), {'canal': 'WEB'})
        assert 'Pagado en línea' not in resp.content.decode('utf-8')

        pago, _ = _iniciar_pago_simulado(client, pasaje)
        resp = client.post(reverse('pagos:simulado_checkout', args=[pago.referencia]), {'accion': 'aprobar'})
        assert resp.status_code == 302

        resp = authenticated_client.get(reverse('pasajes:lista_pasajes'), {'canal': 'WEB'})
        html = resp.content.decode('utf-8')
        assert 'Pagado en línea' in html
        assert pago.referencia in html

    def test_staff_anular_cancela_pagos_pendientes(self, client, authenticated_client, salida):
        pasaje = _crear_reserva_web(salida)
        pago, _ = _iniciar_pago_simulado(client, pasaje)
        resp = authenticated_client.post(reverse('pasajes:anular_pasaje', args=[pasaje.pk]))
        assert resp.status_code == 302
        pago.refresh_from_db()
        assert pago.estado == Pago.ESTADO_CANCELADO
        assert 'anulada' in pago.observacion.lower()

    def test_admin_pago_solo_lectura(self, admin_client, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje)
        url = reverse('admin:pagos_pago_changelist')
        resp = admin_client.get(url)
        assert resp.status_code == 200
        assert pago.referencia in resp.content.decode('utf-8')
        resp = admin_client.get(reverse('admin:pagos_pago_add'))
        assert resp.status_code == 403
        resp = admin_client.get(reverse('admin:pagos_pago_change', args=[pago.pk]))
        assert resp.status_code == 200


# =============================================================================
# Mercado Pago: checkout, webhook y retorno
# =============================================================================


class TestMercadoPagoWebhook:
    def test_iniciar_con_mercadopago_redirige_a_checkout(self, client, mp_settings, salida):
        pasaje = _crear_reserva_web(salida)
        respuesta = {
            'id': 'PREF-999',
            'init_point': 'https://www.mercadopago.com.pe/checkout/v1/redirect?pref_id=PREF-999',
            'sandbox_init_point': 'https://sandbox.mercadopago.com.pe/checkout/v1/redirect?pref_id=PREF-999',
        }
        with patch('pagos.providers.urlopen', return_value=_RespuestaFake(respuesta)):
            resp = client.post(_url_iniciar(pasaje))
        assert resp.status_code == 302
        assert resp.url.startswith('https://sandbox.mercadopago.com.pe/')
        pago = Pago.objects.get(pasaje=pasaje)
        assert pago.proveedor == Pago.PROVEEDOR_MERCADOPAGO
        assert pago.preference_id == 'PREF-999'
        assert pago.checkout_url == resp.url
        log = AuditLog.objects.get(accion=AuditLog.ACCION_PAGO_INICIADO)
        assert log.datos['proveedor'] == 'mercadopago'

    def test_webhook_firma_valida_confirma_pago(self, client, mp_settings, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        datos = _datos_mp(pago)
        url = reverse('pagos:webhook') + '?data.id=999001&type=payment'
        with patch.object(MercadoPagoProvider, 'consultar_pago', return_value=datos) as mock_consultar:
            resp = client.post(
                url,
                data='{}',
                content_type='application/json',
                HTTP_X_SIGNATURE=_firmar_mp('999001'),
                HTTP_X_REQUEST_ID='req-abc',
            )
        assert resp.status_code == 200
        assert resp.content == b'ok'
        mock_consultar.assert_called_once_with('999001')
        pago.refresh_from_db()
        pasaje.refresh_from_db()
        assert pago.estado == Pago.ESTADO_APROBADO
        assert pago.external_id == '999001'
        assert pago.metodo == 'visa'
        assert pasaje.estado == 'VENDIDO'
        assert pasaje.fecha_limite_reserva is None
        log = AuditLog.objects.get(accion=AuditLog.ACCION_PAGO_CONFIRMADO)
        assert log.usuario is None
        assert log.usuario_username == 'pasarela'
        assert log.entidad == 'Pago'
        assert log.datos['codigo'] == pasaje.codigo

    def test_webhook_data_id_en_body_sin_query(self, client, mp_settings, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        datos = _datos_mp(pago, external_id='67890')
        body = json.dumps({'type': 'payment', 'data': {'id': 67890}})
        with patch.object(MercadoPagoProvider, 'consultar_pago', return_value=datos) as mock_consultar:
            resp = client.post(
                reverse('pagos:webhook'),
                data=body,
                content_type='application/json',
                HTTP_X_SIGNATURE=_firmar_mp('67890', request_id='req-2'),
                HTTP_X_REQUEST_ID='req-2',
            )
        assert resp.status_code == 200
        mock_consultar.assert_called_once_with('67890')
        pago.refresh_from_db()
        assert pago.estado == Pago.ESTADO_APROBADO

    def test_webhook_firma_invalida_rechaza(self, client, mp_settings, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        datos = _datos_mp(pago)
        with patch.object(MercadoPagoProvider, 'consultar_pago', return_value=datos) as mock_consultar:
            resp = client.post(
                reverse('pagos:webhook') + '?data.id=999001',
                data='{}',
                content_type='application/json',
                HTTP_X_SIGNATURE=_firmar_mp('999001', secret='otro'),
                HTTP_X_REQUEST_ID='req-abc',
            )
        assert resp.status_code == 401
        mock_consultar.assert_not_called()
        pago.refresh_from_db()
        pasaje.refresh_from_db()
        assert pago.estado == Pago.ESTADO_PENDIENTE
        assert pasaje.estado == 'RESERVADO'
        assert not AuditLog.objects.filter(accion=AuditLog.ACCION_PAGO_CONFIRMADO).exists()

    def test_webhook_sin_secreto_rechaza(self, client, mp_settings, salida):
        mp_settings.MERCADOPAGO_WEBHOOK_SECRET = ''
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        datos = _datos_mp(pago)
        with patch.object(MercadoPagoProvider, 'consultar_pago', return_value=datos) as mock_consultar:
            resp = client.post(
                reverse('pagos:webhook') + '?data.id=999001',
                data='{}',
                content_type='application/json',
                HTTP_X_SIGNATURE=_firmar_mp('999001'),
                HTTP_X_REQUEST_ID='req-abc',
            )
        assert resp.status_code == 401
        mock_consultar.assert_not_called()

    def test_webhook_tipo_no_pago_ignorado(self, client, mp_settings, salida):
        with patch.object(MercadoPagoProvider, 'consultar_pago') as mock_consultar:
            resp = client.post(
                reverse('pagos:webhook') + '?type=merchant_order&data.id=123',
                data='{}',
                content_type='application/json',
            )
        assert resp.status_code == 200
        assert resp.content == b'ignored'
        mock_consultar.assert_not_called()

    def test_webhook_referencia_desconocida_ignorada(self, client, mp_settings, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        datos = _datos_mp(pago, referencia='PAGO-OTRA')
        with patch.object(MercadoPagoProvider, 'consultar_pago', return_value=datos):
            resp = client.post(
                reverse('pagos:webhook') + '?data.id=999001&type=payment',
                data='{}',
                content_type='application/json',
                HTTP_X_SIGNATURE=_firmar_mp('999001'),
                HTTP_X_REQUEST_ID='req-abc',
            )
        assert resp.status_code == 200
        assert resp.content == b'ignored'
        pago.refresh_from_db()
        assert pago.estado == Pago.ESTADO_PENDIENTE

    @pytest.mark.parametrize(
        'monto,moneda',
        [('1.00', 'PEN'), ('45.00', 'USD')],
    )
    def test_webhook_monto_o_moneda_distinta_no_confirma(self, client, mp_settings, salida, monto, moneda):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        datos = _datos_mp(pago, monto=monto, moneda=moneda)
        with patch.object(MercadoPagoProvider, 'consultar_pago', return_value=datos):
            resp = client.post(
                reverse('pagos:webhook') + '?data.id=999001&type=payment',
                data='{}',
                content_type='application/json',
                HTTP_X_SIGNATURE=_firmar_mp('999001'),
                HTTP_X_REQUEST_ID='req-abc',
            )
        assert resp.status_code == 200
        assert resp.content == b'amount_mismatch'
        pago.refresh_from_db()
        pasaje.refresh_from_db()
        assert pago.estado == Pago.ESTADO_PENDIENTE
        assert pasaje.estado == 'RESERVADO'
        log = AuditLog.objects.get(accion=AuditLog.ACCION_PAGO_OBSERVADO)
        assert log.usuario_username == 'pasarela'
        assert not AuditLog.objects.filter(accion=AuditLog.ACCION_PAGO_CONFIRMADO).exists()

    def test_webhook_error_consultando_pago(self, client, mp_settings, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        with patch.object(MercadoPagoProvider, 'consultar_pago', side_effect=PagoOnlineError('caído')):
            resp = client.post(
                reverse('pagos:webhook') + '?data.id=999001&type=payment',
                data='{}',
                content_type='application/json',
                HTTP_X_SIGNATURE=_firmar_mp('999001'),
                HTTP_X_REQUEST_ID='req-abc',
            )
        assert resp.status_code == 502
        pago.refresh_from_db()
        assert pago.estado == Pago.ESTADO_PENDIENTE

    def test_webhook_get_no_permitido(self, client, mp_settings):
        resp = client.get(reverse('pagos:webhook'))
        assert resp.status_code == 405

    def test_webhook_404_si_proveedor_no_es_mercadopago(self, client, salida):
        resp = client.post(reverse('pagos:webhook') + '?data.id=1', data='{}', content_type='application/json')
        assert resp.status_code == 404

    def test_webhook_503_si_falta_token(self, client, mp_settings, salida):
        mp_settings.MERCADOPAGO_ACCESS_TOKEN = ''
        resp = client.post(
            reverse('pagos:webhook') + '?data.id=1&type=payment',
            data='{}',
            content_type='application/json',
        )
        assert resp.status_code == 503

    def test_webhook_idempotente(self, client, mp_settings, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        datos = _datos_mp(pago)
        url = reverse('pagos:webhook') + '?data.id=999001&type=payment'
        kwargs = {
            'data': '{}',
            'content_type': 'application/json',
            'HTTP_X_SIGNATURE': _firmar_mp('999001'),
            'HTTP_X_REQUEST_ID': 'req-abc',
        }
        with patch.object(MercadoPagoProvider, 'consultar_pago', return_value=datos):
            resp1 = client.post(url, **kwargs)
            resp2 = client.post(url, **kwargs)
        assert resp1.status_code == 200
        assert resp2.status_code == 200
        assert AuditLog.objects.filter(accion=AuditLog.ACCION_PAGO_CONFIRMADO).count() == 1
        assert Pago.objects.filter(pasaje=pasaje, estado=Pago.ESTADO_APROBADO).count() == 1

    def test_webhook_pago_rechazado(self, client, mp_settings, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        datos = _datos_mp(pago, estado=Pago.ESTADO_RECHAZADO, payload={'status': 'rejected'})
        with patch.object(MercadoPagoProvider, 'consultar_pago', return_value=datos):
            resp = client.post(
                reverse('pagos:webhook') + '?data.id=999001&type=payment',
                data='{}',
                content_type='application/json',
                HTTP_X_SIGNATURE=_firmar_mp('999001'),
                HTTP_X_REQUEST_ID='req-abc',
            )
        assert resp.status_code == 200
        pago.refresh_from_db()
        pasaje.refresh_from_db()
        assert pago.estado == Pago.ESTADO_RECHAZADO
        assert pasaje.estado == 'RESERVADO'
        log = AuditLog.objects.get(accion=AuditLog.ACCION_PAGO_RECHAZADO)
        assert log.usuario_username == 'pasarela'

    def test_retorno_mercadopago_consulta_y_confirma(self, client, mp_settings, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        datos = _datos_mp(pago)
        with patch.object(MercadoPagoProvider, 'consultar_pago', return_value=datos) as mock_consultar:
            resp = client.get(
                reverse('pagos:retorno'),
                {'ref': pago.referencia, 'payment_id': '999001', 'status': 'approved'},
            )
        assert resp.status_code == 302
        assert resp.url == reverse('venta_online:detalle_reserva', args=[pasaje.codigo])
        mock_consultar.assert_called_once_with('999001')
        pago.refresh_from_db()
        pasaje.refresh_from_db()
        assert pago.estado == Pago.ESTADO_APROBADO
        assert pasaje.estado == 'VENDIDO'

    def test_retorno_mercadopago_sin_payment_id_no_confirma(self, client, mp_settings, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        resp = client.get(reverse('pagos:retorno'), {'ref': pago.referencia, 'status': 'approved'})
        assert resp.status_code == 302
        pago.refresh_from_db()
        assert pago.estado == Pago.ESTADO_PENDIENTE

    def test_retorno_mercadopago_monto_distinto_no_confirma(self, client, mp_settings, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        datos = _datos_mp(pago, monto='1.00')
        with patch.object(MercadoPagoProvider, 'consultar_pago', return_value=datos):
            resp = client.get(reverse('pagos:retorno'), {'ref': pago.referencia, 'payment_id': '999001'})
        assert resp.status_code == 302
        pago.refresh_from_db()
        pasaje.refresh_from_db()
        assert pago.estado == Pago.ESTADO_PENDIENTE
        assert 'no coinciden' in pago.observacion.lower()
        assert pasaje.estado == 'RESERVADO'
        assert AuditLog.objects.filter(accion=AuditLog.ACCION_PAGO_OBSERVADO).exists()

    def test_retorno_mercadopago_referencia_distinta_no_confirma(self, client, mp_settings, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        datos = _datos_mp(pago, referencia='PAGO-OTRA')
        with patch.object(MercadoPagoProvider, 'consultar_pago', return_value=datos):
            resp = client.get(reverse('pagos:retorno'), {'ref': pago.referencia, 'payment_id': '999001'})
        assert resp.status_code == 302
        pago.refresh_from_db()
        assert pago.estado == Pago.ESTADO_PENDIENTE
        assert AuditLog.objects.filter(accion=AuditLog.ACCION_PAGO_OBSERVADO).exists()

    def test_retorno_mercadopago_error_proveedor_no_rompe(self, client, mp_settings, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO)
        with patch.object(MercadoPagoProvider, 'consultar_pago', side_effect=PagoOnlineError('timeout')):
            resp = client.get(reverse('pagos:retorno'), {'ref': pago.referencia, 'payment_id': '999001'})
        assert resp.status_code == 302
        assert resp.url == reverse('venta_online:detalle_reserva', args=[pasaje.codigo])
        pago.refresh_from_db()
        assert pago.estado == Pago.ESTADO_PENDIENTE

    def test_retorno_mercadopago_ya_aprobado_no_reconsulta(self, client, mp_settings, salida):
        pasaje = _crear_reserva_web(salida)
        pago = _crear_pago(pasaje, proveedor=Pago.PROVEEDOR_MERCADOPAGO, estado=Pago.ESTADO_APROBADO)
        with patch.object(MercadoPagoProvider, 'consultar_pago') as mock_consultar:
            resp = client.get(reverse('pagos:retorno'), {'ref': pago.referencia, 'payment_id': '999001'})
        assert resp.status_code == 302
        mock_consultar.assert_not_called()


# =============================================================================
# Validación de settings de producción
# =============================================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _importar_settings_produccion(**overrides):
    env = os.environ.copy()
    env.update(
        {
            'DJANGO_ENV': 'production',
            'DJANGO_SECRET_KEY': 'clave-de-produccion-para-tests-con-mas-de-50-caracteres-0123456789',
            'ALLOWED_HOSTS': 'ventosur.com',
            'DB_PASSWORD': 'db-password-prueba',
            'PAGOS_PROVIDER': 'ninguno',
            'PAGOS_MONEDA': 'PEN',
            'MERCADOPAGO_ACCESS_TOKEN': '',
            'MERCADOPAGO_WEBHOOK_SECRET': '',
        }
    )
    env.update(overrides)
    return subprocess.run(
        [
            sys.executable,
            '-c',
            'import config.settings as s; print(s.PAGOS_PROVIDER, s.PAGOS_MONEDA)',
        ],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


class TestSettingsProduccion:
    def test_simulado_prohibido_en_produccion(self):
        resultado = _importar_settings_produccion(PAGOS_PROVIDER='simulado')
        assert resultado.returncode != 0
        assert 'PAGOS_PROVIDER en producción' in resultado.stderr

    def test_proveedor_desconocido_prohibido(self):
        resultado = _importar_settings_produccion(PAGOS_PROVIDER='otro')
        assert resultado.returncode != 0
        assert 'PAGOS_PROVIDER en producción' in resultado.stderr

    def test_ninguno_permitido(self):
        resultado = _importar_settings_produccion(PAGOS_PROVIDER='ninguno')
        assert resultado.returncode == 0, resultado.stderr
        assert resultado.stdout.strip() == 'ninguno PEN'

    def test_mercadopago_exige_token(self):
        resultado = _importar_settings_produccion(PAGOS_PROVIDER='mercadopago')
        assert resultado.returncode != 0
        assert 'MERCADOPAGO_ACCESS_TOKEN es obligatorio' in resultado.stderr

    def test_mercadopago_exige_secreto_webhook(self):
        resultado = _importar_settings_produccion(
            PAGOS_PROVIDER='mercadopago',
            MERCADOPAGO_ACCESS_TOKEN='APP-123456',
        )
        assert resultado.returncode != 0
        assert 'MERCADOPAGO_WEBHOOK_SECRET es obligatorio' in resultado.stderr

    def test_mercadopago_configurado(self):
        resultado = _importar_settings_produccion(
            PAGOS_PROVIDER='mercadopago',
            MERCADOPAGO_ACCESS_TOKEN='APP-123456',
            MERCADOPAGO_WEBHOOK_SECRET='secreto-produccion',
        )
        assert resultado.returncode == 0, resultado.stderr
        assert resultado.stdout.strip() == 'mercadopago PEN'
