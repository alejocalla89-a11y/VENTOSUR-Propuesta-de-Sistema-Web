"""
Tests de la venta online pública: búsqueda, croquis, reserva con expiración,
código/QR, consulta, protección antiabuso, integración con taquilla y auditoría.
"""

import re
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from auditoria.models import AuditLog
from flota.models import Bus, Salida
from pasajes.models import Pasaje
from pasajes.services import (
    crear_reserva_web,
    enmascarar_dni,
    enmascarar_email,
    enmascarar_telefono,
    expirar_reservas_vencidas,
    generar_codigo_reserva,
)
from venta_online.qr import generar_qr_svg

pytestmark = pytest.mark.django_db


def _datos_pasajero(**overrides):
    datos = {
        'pasajero_nombre': 'Rosa Quispe Mamani',
        'pasajero_dni': '71234567',
        'pasajero_telefono': '999 888 777',
        'pasajero_email': 'rosa@example.com',
        'acepta_terminos': 'on',
        'website': '',
    }
    datos.update(overrides)
    return datos


def _asiento_libre(salida):
    ocupados = Pasaje.objects.filter(
        salida=salida,
        estado__in=['VENDIDO', 'RESERVADO'],
    ).values_list('asiento_id', flat=True)
    return salida.bus.asientos.exclude(id__in=ocupados).first()


def _crear_reserva(salida, **overrides):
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


@pytest.fixture(autouse=True)
def _limpiar_cache():
    cache.clear()
    yield
    cache.clear()


# =============================================================================
# Modelo y servicios
# =============================================================================


class TestModeloYServicios:
    def test_pasaje_taquilla_por_defecto(self, pasaje_vendido):
        assert pasaje_vendido.canal == 'TAQUILLA'
        assert pasaje_vendido.codigo is None
        assert pasaje_vendido.vendedor is not None
        assert pasaje_vendido.es_web is False

    def test_generar_codigo_formato(self):
        codigo = generar_codigo_reserva()
        assert re.fullmatch(r'TJ-[A-HJ-KM-NP-Z2-9]{8}', codigo)
        assert len(codigo) == 11

    def test_generar_codigo_unico(self):
        codigos = {generar_codigo_reserva() for _ in range(20)}
        assert len(codigos) == 20

    def test_crear_reserva_web(self, salida):
        asiento = _asiento_libre(salida)
        pasaje = crear_reserva_web(
            salida=salida,
            asiento=asiento,
            nombre='Rosa Quispe',
            dni='71234567',
            telefono='999888777',
            email='rosa@example.com',
        )

        assert pasaje.estado == 'RESERVADO'
        assert pasaje.canal == 'WEB'
        assert pasaje.vendedor is None
        assert pasaje.precio == salida.ruta.precio_pasaje
        assert pasaje.pasajero_email == 'rosa@example.com'
        assert pasaje.fecha_limite_reserva is not None
        diff = pasaje.fecha_limite_reserva - timezone.now()
        assert timedelta(minutes=29) < diff < timedelta(minutes=31)
        assert pasaje.codigo.startswith('TJ-')
        assert pasaje.es_web is True

    def test_reserva_vencida_property(self, salida):
        pasaje = _crear_reserva(salida)
        assert pasaje.reserva_vencida is False
        Pasaje.objects.filter(pk=pasaje.pk).update(fecha_limite_reserva=timezone.now() - timedelta(seconds=1))
        pasaje.refresh_from_db()
        assert pasaje.reserva_vencida is True

    def test_expirar_reservas_vencidas(self, salida):
        pasaje = _crear_reserva(salida)
        Pasaje.objects.filter(pk=pasaje.pk).update(fecha_limite_reserva=timezone.now() - timedelta(minutes=1))
        liberadas = expirar_reservas_vencidas()
        assert liberadas == 1
        pasaje.refresh_from_db()
        assert pasaje.estado == 'ANULADO'
        assert 'vencida' in pasaje.observacion.lower()

    def test_expirar_no_toca_reservas_vigentes(self, salida):
        pasaje = _crear_reserva(salida)
        assert expirar_reservas_vencidas() == 0
        pasaje.refresh_from_db()
        assert pasaje.estado == 'RESERVADO'

    def test_enmascarar_datos(self):
        assert enmascarar_dni('71234567') == '71****67'
        assert enmascarar_dni('12') == '****'
        assert enmascarar_telefono('999888777') == '99***77'
        assert enmascarar_telefono('') == ''
        assert enmascarar_email('rosa@example.com') == 'ro***@example.com'
        assert enmascarar_email('a@example.com') == '***@example.com'
        assert enmascarar_email('sin-correo') == ''

    def test_qr_svg(self):
        svg = generar_qr_svg('https://ventosur.pe/online/reserva/TJ-AB12CD34/')
        assert svg.startswith('<svg')
        assert '<path' in svg


# =============================================================================
# Landing, búsqueda y croquis
# =============================================================================


class TestLandingYBusqueda:
    def test_inicio_publico_anonimo(self, client, salida):
        resp = client.get(reverse('venta_online:inicio'))
        assert resp.status_code == 200
        html = resp.content.decode('utf-8')
        assert 'Viaja seguro con VentoSur' in html
        assert 'Próximas salidas' in html
        assert str(salida.ruta) in html
        assert reverse('venta_online:inicio') in html
        assert 'Comprar Pasajes' in html

    def test_inicio_muestra_rutas_con_salidas(self, client, salida, ruta_jul_cusco):
        resp = client.get(reverse('venta_online:inicio'))
        assert resp.status_code == 200
        assert str(ruta_jul_cusco) in resp.content.decode('utf-8')

    def test_resultados_lista_salidas(self, client, salida):
        resp = client.get(reverse('venta_online:salidas'))
        assert resp.status_code == 200
        html = resp.content.decode('utf-8')
        assert str(salida.ruta) in html
        assert 'Elegir asiento' in html
        assert '40' in html  # total de asientos del bus fixture

    def test_resultados_filtra_por_origen(self, client, salida, agencia_juliaca, agencia_cusco):
        resp = client.get(reverse('venta_online:salidas'), {'origen': agencia_juliaca.pk})
        assert resp.status_code == 200
        assert str(salida.ruta) in resp.content.decode('utf-8')

        resp = client.get(reverse('venta_online:salidas'), {'origen': agencia_cusco.pk})
        assert resp.status_code == 200
        assert str(salida.ruta) not in resp.content.decode('utf-8')
        assert 'No encontramos salidas disponibles' in resp.content.decode('utf-8')

    def test_resultados_filtra_por_fecha(self, client, salida):
        fecha_salida = timezone.localtime(salida.fecha_hora_salida).date()
        resp = client.get(reverse('venta_online:salidas'), {'fecha': fecha_salida.isoformat()})
        assert resp.status_code == 200
        assert str(salida.ruta) in resp.content.decode('utf-8')

        otra_fecha = (fecha_salida + timedelta(days=5)).isoformat()
        resp = client.get(reverse('venta_online:salidas'), {'fecha': otra_fecha})
        assert resp.status_code == 200
        assert 'No encontramos salidas disponibles' in resp.content.decode('utf-8')

    def test_busqueda_mismo_origen_y_destino(self, client, salida, agencia_juliaca):
        resp = client.get(
            reverse('venta_online:salidas'),
            {'origen': agencia_juliaca.pk, 'destino': agencia_juliaca.pk},
        )
        assert resp.status_code == 200
        html = resp.content.decode('utf-8')
        assert 'deben ser diferentes' in html
        assert 'No encontramos salidas disponibles' in html

    def test_busqueda_fecha_pasada(self, client, salida):
        ayer = (timezone.localdate() - timedelta(days=1)).isoformat()
        resp = client.get(reverse('venta_online:salidas'), {'fecha': ayer})
        assert resp.status_code == 200
        assert 'no puede ser anterior a hoy' in resp.content.decode('utf-8')

    def test_salida_pasada_no_aparece(self, client, salida):
        Salida.objects.create(
            ruta=salida.ruta,
            bus=salida.bus,
            conductor=salida.conductor,
            fecha_hora_salida=timezone.now() - timedelta(hours=1),
            estado='PROGRAMADA',
        )
        resp = client.get(reverse('venta_online:salidas'))
        html = resp.content.decode('utf-8')
        assert html.count('Elegir asiento') == 1

    def test_salida_cancelada_no_aparece(self, client, salida):
        salida.estado = 'CANCELADA'
        salida.save(update_fields=['estado'])
        resp = client.get(reverse('venta_online:salidas'))
        assert 'No encontramos salidas disponibles' in resp.content.decode('utf-8')

    def test_salida_sin_disponibilidad_no_aparece(self, client, ruta_jul_cusco, conductor):
        bus = Bus.objects.create(placa='ZZZ-001', modelo='Mini', filas=1, columnas=2)
        salida = Salida.objects.create(
            ruta=ruta_jul_cusco,
            bus=bus,
            conductor=conductor,
            fecha_hora_salida=timezone.now() + timedelta(hours=5),
            estado='PROGRAMADA',
        )
        for asiento in bus.asientos.all():
            Pasaje.objects.create(
                salida=salida,
                asiento=asiento,
                pasajero_dni='70000000',
                pasajero_nombre='Ocupado',
                precio=ruta_jul_cusco.precio_pasaje,
                estado='VENDIDO',
            )
        resp = client.get(reverse('venta_online:salidas'))
        assert str(salida.ruta) not in resp.content.decode('utf-8')

    def test_detalle_salida_muestra_croquis(self, client, salida, pasaje_vendido):
        resp = client.get(reverse('venta_online:detalle_salida', args=[salida.id]))
        assert resp.status_code == 200
        html = resp.content.decode('utf-8')
        assert 'Croquis del bus' in html
        assert 'Elige tu asiento' in html
        assert '39 de 40' in html
        libre = _asiento_libre(salida)
        assert f'?asiento={libre.id}"' in html
        assert f'?asiento={pasaje_vendido.asiento_id}"' not in html

    def test_detalle_salida_redirige_con_aviso_si_pasada(self, client, salida):
        salida.fecha_hora_salida = timezone.now() - timedelta(hours=1)
        salida.save(update_fields=['fecha_hora_salida'])
        resp = client.get(reverse('venta_online:detalle_salida', args=[salida.id]), follow=True)
        assert resp.redirect_chain[-1][0] == reverse('venta_online:salidas')
        assert resp.status_code == 200
        assert 'ya partió o finalizó' in resp.content.decode('utf-8')

    def test_detalle_salida_redirige_con_aviso_si_cancelada(self, client, salida):
        salida.estado = 'CANCELADA'
        salida.save(update_fields=['estado'])
        resp = client.get(reverse('venta_online:detalle_salida', args=[salida.id]), follow=True)
        assert resp.redirect_chain[-1][0] == reverse('venta_online:salidas')
        assert resp.status_code == 200
        assert 'fue cancelada' in resp.content.decode('utf-8')

    def test_detalle_salida_respeta_antelacion_minima(self, client, salida):
        salida.fecha_hora_salida = timezone.now() + timedelta(minutes=10)
        salida.save(update_fields=['fecha_hora_salida'])
        resp = client.get(reverse('venta_online:detalle_salida', args=[salida.id]), follow=True)
        assert resp.redirect_chain[-1][0] == reverse('venta_online:salidas')
        assert resp.status_code == 200
        assert 'ya cerró' in resp.content.decode('utf-8')

    def test_detalle_salida_404_si_no_existe(self, client):
        resp = client.get(reverse('venta_online:detalle_salida', args=[999999]))
        assert resp.status_code == 404

    def test_detalle_salida_expira_reservas_vencidas(self, client, salida):
        pasaje = _crear_reserva(salida)
        Pasaje.objects.filter(pk=pasaje.pk).update(fecha_limite_reserva=timezone.now() - timedelta(minutes=5))
        resp = client.get(reverse('venta_online:detalle_salida', args=[salida.id]))
        assert resp.status_code == 200
        pasaje.refresh_from_db()
        assert pasaje.estado == 'ANULADO'
        # El asiento liberado vuelve a ser enlazable.
        assert f'?asiento={pasaje.asiento_id}' in resp.content.decode('utf-8')


# =============================================================================
# Reserva web
# =============================================================================


class TestReservaWeb:
    def test_get_reservar_muestra_formulario(self, client, salida):
        asiento = _asiento_libre(salida)
        resp = client.get(reverse('venta_online:reservar', args=[salida.id]), {'asiento': asiento.id})
        assert resp.status_code == 200
        html = resp.content.decode('utf-8')
        assert f'Asiento {asiento.numero}' in html
        assert 'Datos del pasajero' in html
        assert str(salida.ruta) in html

    def test_get_reservar_sin_asiento_redirige(self, client, salida):
        resp = client.get(reverse('venta_online:reservar', args=[salida.id]))
        assert resp.status_code == 302
        assert reverse('venta_online:detalle_salida', args=[salida.id]) in resp.url

    def test_get_reservar_asiento_ocupado_redirige(self, client, salida, pasaje_vendido):
        resp = client.get(
            reverse('venta_online:reservar', args=[salida.id]),
            {'asiento': pasaje_vendido.asiento_id},
        )
        assert resp.status_code == 302
        assert reverse('venta_online:detalle_salida', args=[salida.id]) in resp.url

    def test_get_reservar_asiento_de_otro_bus_404(self, client, salida, conductor):
        otro_bus = Bus.objects.create(placa='ZZZ-002', modelo='Otro', filas=1, columnas=2)
        asiento = otro_bus.asientos.first()
        resp = client.get(reverse('venta_online:reservar', args=[salida.id]), {'asiento': asiento.id})
        assert resp.status_code == 404

    def test_post_crea_reserva_web(self, client, salida):
        asiento = _asiento_libre(salida)
        url = reverse('venta_online:reservar', args=[salida.id]) + f'?asiento={asiento.id}'
        resp = client.post(url, _datos_pasajero())
        assert resp.status_code == 302
        pasaje = Pasaje.objects.get(salida=salida, asiento=asiento)
        assert resp.url == reverse('venta_online:detalle_reserva', args=[pasaje.codigo])
        assert pasaje.estado == 'RESERVADO'
        assert pasaje.canal == 'WEB'
        assert pasaje.vendedor is None
        assert pasaje.precio == Decimal('45.00')
        assert pasaje.pasajero_nombre == 'Rosa Quispe Mamani'
        assert pasaje.pasajero_dni == '71234567'
        assert pasaje.pasajero_telefono == '999 888 777'
        assert pasaje.pasajero_email == 'rosa@example.com'
        assert pasaje.codigo.startswith('TJ-')

        log = AuditLog.objects.get(accion=AuditLog.ACCION_RESERVA_WEB)
        assert log.entidad == 'Pasaje'
        assert log.entidad_id == str(pasaje.pk)
        assert log.usuario is None
        assert log.usuario_username == 'venta-web'
        assert log.datos['codigo'] == pasaje.codigo
        assert log.datos['canal'] == 'WEB'
        assert log.datos['asiento_numero'] == asiento.numero

    def test_post_ignora_precio_enviado(self, client, salida):
        asiento = _asiento_libre(salida)
        url = reverse('venta_online:reservar', args=[salida.id]) + f'?asiento={asiento.id}'
        resp = client.post(url, _datos_pasajero(precio='1.00'))
        assert resp.status_code == 302
        pasaje = Pasaje.objects.get(salida=salida, asiento=asiento)
        assert pasaje.precio == Decimal('45.00')

    @pytest.mark.parametrize(
        'campo,valor',
        [
            ('pasajero_dni', '123'),
            ('pasajero_dni', 'abcdefgh'),
            ('pasajero_email', 'no-es-correo'),
            ('pasajero_telefono', '12'),
            ('pasajero_nombre', '  '),
        ],
    )
    def test_post_datos_invalidos_no_crea(self, client, salida, campo, valor):
        asiento = _asiento_libre(salida)
        url = reverse('venta_online:reservar', args=[salida.id]) + f'?asiento={asiento.id}'
        resp = client.post(url, _datos_pasajero(**{campo: valor}))
        assert resp.status_code == 200
        assert not Pasaje.objects.filter(salida=salida).exists()

    def test_post_sin_aceptar_terminos(self, client, salida):
        asiento = _asiento_libre(salida)
        datos = _datos_pasajero()
        datos.pop('acepta_terminos')
        url = reverse('venta_online:reservar', args=[salida.id]) + f'?asiento={asiento.id}'
        resp = client.post(url, datos)
        assert resp.status_code == 200
        assert 'Debes aceptar las condiciones' in resp.content.decode('utf-8')
        assert not Pasaje.objects.filter(salida=salida).exists()

    def test_post_honeypot_rechaza(self, client, salida):
        asiento = _asiento_libre(salida)
        url = reverse('venta_online:reservar', args=[salida.id]) + f'?asiento={asiento.id}'
        resp = client.post(url, _datos_pasajero(website='http://spam.example'))
        assert resp.status_code == 200
        assert not Pasaje.objects.filter(salida=salida).exists()

    def test_post_asiento_ocupado_redirige(self, client, salida, pasaje_vendido):
        url = reverse('venta_online:reservar', args=[salida.id]) + f'?asiento={pasaje_vendido.asiento_id}'
        resp = client.post(url, _datos_pasajero())
        assert resp.status_code == 302
        assert Pasaje.objects.filter(salida=salida).count() == 1

    def test_post_concurrencia_integrity_error(self, client, salida, pasaje_vendido):
        """Si el asiento se ocupa entre la validación y el INSERT, no hay sobreventa."""
        url = reverse('venta_online:reservar', args=[salida.id]) + f'?asiento={pasaje_vendido.asiento_id}'
        with patch('venta_online.views._asiento_ocupado', return_value=False):
            resp = client.post(url, _datos_pasajero())
        assert resp.status_code == 302
        assert reverse('venta_online:detalle_salida', args=[salida.id]) in resp.url
        assert Pasaje.objects.filter(salida=salida).count() == 1

    def test_post_salida_no_publica_redirige_con_aviso(self, client, salida):
        salida.estado = 'CANCELADA'
        salida.save(update_fields=['estado'])
        url = reverse('venta_online:reservar', args=[salida.id]) + f'?asiento={salida.bus.asientos.first().id}'
        resp = client.post(url, _datos_pasajero(), follow=True)
        assert resp.redirect_chain[-1][0] == reverse('venta_online:salidas')
        assert 'fue cancelada' in resp.content.decode('utf-8')
        assert not Pasaje.objects.filter(salida=salida).exists()

    def test_csrf_requerido(self, salida):
        cliente = Client(enforce_csrf_checks=True)
        asiento = _asiento_libre(salida)
        url = reverse('venta_online:reservar', args=[salida.id]) + f'?asiento={asiento.id}'
        resp = cliente.post(url, _datos_pasajero())
        assert resp.status_code == 403
        assert not Pasaje.objects.filter(salida=salida).exists()

    @override_settings(VENTA_ONLINE_MAX_RESERVAS_POR_HORA=2)
    def test_limite_de_intentos_por_ip(self, client, salida):
        asiento = _asiento_libre(salida)
        url = reverse('venta_online:reservar', args=[salida.id]) + f'?asiento={asiento.id}'
        datos_invalidos = _datos_pasajero(pasajero_dni='123')
        assert client.post(url, datos_invalidos).status_code == 200
        assert client.post(url, datos_invalidos).status_code == 200
        resp = client.post(url, datos_invalidos)
        assert resp.status_code == 429
        assert 'Demasiados intentos' in resp.content.decode('utf-8')
        assert not Pasaje.objects.filter(salida=salida).exists()

    @override_settings(VENTA_ONLINE_MAX_RESERVAS_POR_HORA=0)
    def test_limite_desactivado(self, client, salida):
        asiento = _asiento_libre(salida)
        url = reverse('venta_online:reservar', args=[salida.id]) + f'?asiento={asiento.id}'
        datos_invalidos = _datos_pasajero(pasajero_dni='123')
        for _ in range(4):
            assert client.post(url, datos_invalidos).status_code == 200

    def test_reserva_web_visible_para_staff_y_filtrable(self, authenticated_client, salida):
        pasaje = _crear_reserva(salida)
        resp = authenticated_client.get(reverse('pasajes:lista_pasajes'))
        html = resp.content.decode('utf-8')
        assert pasaje.codigo in html
        assert 'Web' in html

        resp_web = authenticated_client.get(reverse('pasajes:lista_pasajes'), {'canal': 'WEB'})
        assert pasaje.codigo in resp_web.content.decode('utf-8')

        resp_taquilla = authenticated_client.get(reverse('pasajes:lista_pasajes'), {'canal': 'TAQUILLA'})
        assert pasaje.codigo not in resp_taquilla.content.decode('utf-8')

    def test_staff_confirma_reserva_web(self, authenticated_client, salida):
        pasaje = _crear_reserva(salida)
        resp = authenticated_client.get(reverse('pasajes:confirmar_reserva', args=[pasaje.pk]))
        assert resp.status_code == 302
        pasaje.refresh_from_db()
        assert pasaje.estado == 'VENDIDO'
        assert pasaje.fecha_limite_reserva is None
        log = AuditLog.objects.filter(accion=AuditLog.ACCION_CONFIRMAR_RESERVA).first()
        assert log is not None
        assert log.datos['canal'] == 'WEB'
        assert log.datos['codigo'] == pasaje.codigo


# =============================================================================
# Confirmación, QR, ticket y consulta
# =============================================================================


class TestConfirmacionYConsulta:
    def test_detalle_reserva_muestra_codigo_qr_y_datos_enmascarados(self, client, salida):
        pasaje = _crear_reserva(salida, asiento=_asiento_libre(salida))
        resp = client.get(reverse('venta_online:detalle_reserva', args=[pasaje.codigo]))
        assert resp.status_code == 200
        html = resp.content.decode('utf-8')
        assert pasaje.codigo in html
        assert '<svg' in html
        assert 'Reservado' in html
        assert '71****67' in html
        assert '99***77' in html
        assert 'ro***@example.com' in html
        # Datos completos no deben exponerse en la pantalla pública.
        assert '71234567' not in html
        assert '999888777' not in html
        assert 'rosa@example.com' not in html
        assert 'contador-reserva' in html

    def test_detalle_reserva_codigo_minusculas(self, client, salida):
        pasaje = _crear_reserva(salida)
        resp = client.get(reverse('venta_online:detalle_reserva', args=[pasaje.codigo.lower()]))
        assert resp.status_code == 200

    def test_detalle_reserva_vencida_se_anula(self, client, salida):
        pasaje = _crear_reserva(salida)
        Pasaje.objects.filter(pk=pasaje.pk).update(fecha_limite_reserva=timezone.now() - timedelta(minutes=1))
        resp = client.get(reverse('venta_online:detalle_reserva', args=[pasaje.codigo]))
        assert resp.status_code == 200
        html = resp.content.decode('utf-8')
        assert 'Reserva vencida' in html
        assert '<svg' not in html
        pasaje.refresh_from_db()
        assert pasaje.estado == 'ANULADO'

    def test_detalle_reserva_404_codigo_inexistente(self, client):
        resp = client.get(reverse('venta_online:detalle_reserva', args=['TJ-NOEXISTE']))
        assert resp.status_code == 404

    def test_detalle_reserva_ignora_pasajes_de_taquilla(self, client, salida, user_boletero):
        asiento = _asiento_libre(salida)
        Pasaje.objects.create(
            salida=salida,
            asiento=asiento,
            pasajero_dni='70001111',
            pasajero_nombre='Taquilla',
            precio=salida.ruta.precio_pasaje,
            estado='VENDIDO',
            vendedor=user_boletero,
            codigo='TJ-TAQUILLA',
        )
        resp = client.get(reverse('venta_online:detalle_reserva', args=['TJ-TAQUILLA']))
        assert resp.status_code == 404

    def test_ticket_activo(self, client, salida):
        pasaje = _crear_reserva(salida)
        resp = client.get(reverse('venta_online:ticket', args=[pasaje.codigo]))
        assert resp.status_code == 200
        html = resp.content.decode('utf-8')
        assert pasaje.codigo in html
        assert '<svg' in html
        assert 'Imprimir' in html
        assert '71****67' in html

    def test_ticket_vencido_muestra_anulado(self, client, salida):
        pasaje = _crear_reserva(salida)
        Pasaje.objects.filter(pk=pasaje.pk).update(fecha_limite_reserva=timezone.now() - timedelta(minutes=1))
        resp = client.get(reverse('venta_online:ticket', args=[pasaje.codigo]))
        assert resp.status_code == 200
        html = resp.content.decode('utf-8')
        assert 'ANULADO' in html
        assert '<svg' not in html

    def test_consulta_redirige_si_existe(self, client, salida):
        pasaje = _crear_reserva(salida)
        resp = client.get(reverse('venta_online:consulta'), {'codigo': pasaje.codigo.lower()})
        assert resp.status_code == 302
        assert resp.url == reverse('venta_online:detalle_reserva', args=[pasaje.codigo])

    def test_consulta_formato_invalido(self, client):
        resp = client.get(reverse('venta_online:consulta'), {'codigo': 'ABC'})
        assert resp.status_code == 200
        assert 'formato TJ-XXXXXXXX' in resp.content.decode('utf-8')

    def test_consulta_codigo_inexistente(self, client):
        resp = client.get(reverse('venta_online:consulta'), {'codigo': 'TJ-AAAAAAAA'})
        assert resp.status_code == 200
        assert 'No encontramos ninguna reserva' in resp.content.decode('utf-8')

    def test_consulta_pagina_vacia(self, client):
        resp = client.get(reverse('venta_online:consulta'))
        assert resp.status_code == 200
        assert 'Consulta tu reserva' in resp.content.decode('utf-8')


# =============================================================================
# Integración con reportes (vendedor nulo en ventas web)
# =============================================================================


class TestReportesConVentaWeb:
    def test_reporte_excel_incluye_venta_web(self, admin_client, salida):
        pasaje = _crear_reserva(salida)
        Pasaje.objects.filter(pk=pasaje.pk).update(estado='VENDIDO')
        hoy = timezone.localdate().isoformat()
        resp = admin_client.get(
            reverse('finanzas:reportes'), {'fecha_inicio': hoy, 'fecha_fin': hoy, 'export': 'excel'}
        )
        assert resp.status_code == 200
        wb = load_workbook(BytesIO(resp.content))
        ws = wb.active
        usuarios = [row[4] for row in ws.iter_rows(min_row=2, values_only=True) if row[0] == 'Pasaje']
        assert 'Venta web' in usuarios
