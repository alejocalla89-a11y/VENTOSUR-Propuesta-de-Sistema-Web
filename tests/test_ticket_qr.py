"""
Tests del Paso 4 — Ticket QR: boleto digital en PDF, verificación de boletos y
registro/reversión de abordaje por el personal, con auditoría e integración
en los listados de staff.

Cubre:
- Generación de QR PNG y PDF del boleto (solo pasajes web VENDIDO).
- Enlaces de descarga en confirmación/ticket.
- Permisos por rol de las vistas de abordaje.
- Búsqueda por código, URL escaneada y DNI; panel de salidas próximas.
- Registro de abordaje (idempotencia, estados inválidos, salidas no aptas).
- Reversión de abordaje (solo ADMIN/JEFE, auditada).
- Bloqueo de anulación/postergación tras abordar.
- Integración con lista de boletos, manifiesto y auditoría.
"""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from auditoria.models import AuditLog
from flota.models import Salida
from pagos.models import Pago
from pasajes.models import Pasaje
from pasajes.services import (
    AbordajeError,
    enmascarar_dni,
    evaluar_abordaje,
    extraer_codigo_reserva,
    generar_codigo_reserva,
    registrar_abordaje,
    revertir_abordaje,
)
from venta_online.pdf import generar_pdf_boleto, generar_qr_png

pytestmark = pytest.mark.django_db


# =============================================================================
# Helpers
# =============================================================================


def _asiento_libre(salida):
    ocupados = Pasaje.objects.filter(salida=salida, estado__in=['VENDIDO', 'RESERVADO']).values_list(
        'asiento_id', flat=True
    )
    return salida.bus.asientos.exclude(id__in=ocupados).order_by('numero').first()


def _crear_pasaje(
    salida,
    *,
    estado='VENDIDO',
    canal='WEB',
    codigo=None,
    dni='71234567',
    nombre='Rosa Quispe',
    asiento=None,
    vendedor=None,
):
    if asiento is None:
        asiento = _asiento_libre(salida)
    if canal == 'WEB' and codigo is None:
        codigo = generar_codigo_reserva()
    return Pasaje.objects.create(
        salida=salida,
        asiento=asiento,
        pasajero_dni=dni,
        pasajero_nombre=nombre,
        pasajero_telefono='999888777',
        pasajero_email='rosa@example.com',
        precio=salida.ruta.precio_pasaje,
        estado=estado,
        canal=canal,
        codigo=codigo,
        vendedor=vendedor,
    )


def _pago_aprobado(pasaje, referencia='PAGO-ABCDEF1234567890ABCD'):
    return Pago.objects.create(
        pasaje=pasaje,
        proveedor=Pago.PROVEEDOR_SIMULADO,
        referencia=referencia,
        monto=pasaje.precio,
        moneda='PEN',
        estado=Pago.ESTADO_APROBADO,
        metodo='simulado',
        fecha_pago=timezone.now(),
    )


def _salida_extra(salida, *, horas=8, estado='PROGRAMADA', activo=True):
    return Salida.objects.create(
        ruta=salida.ruta,
        bus=salida.bus,
        conductor=salida.conductor,
        fecha_hora_salida=timezone.now() + timedelta(hours=horas),
        estado=estado,
        activo=activo,
    )


def _como(client, usuario):
    client.force_login(usuario)
    return client


# =============================================================================
# QR y PDF
# =============================================================================


class TestQRYPDF:
    def test_qr_png_es_una_imagen_png_valida(self):
        png = generar_qr_png('https://ventosur.pe/online/reserva/VS-AB12CD34/')
        assert png.startswith(b'\x89PNG\r\n\x1a\n')
        assert len(png) > 200

    def test_pdf_boleto_es_un_pdf_valido(self, salida):
        pasaje = _crear_pasaje(salida)
        url = f'https://ventosur.pe/online/reserva/{pasaje.codigo}/'
        pdf = generar_pdf_boleto(pasaje, url)
        assert pdf.startswith(b'%PDF-')
        assert len(pdf) > 3000
        assert b'%%EOF' in pdf[-32:]

    def test_pdf_con_pago_aprobado_y_pasajero_largo(self, salida):
        pasaje = _crear_pasaje(
            salida,
            nombre='María de los Ángeles Quispe Mamani & Huanca <probando>',
            dni='00112233',
        )
        pago = _pago_aprobado(pasaje)
        pdf = generar_pdf_boleto(pasaje, f'https://ventosur.pe/online/reserva/{pasaje.codigo}/', pago)
        assert pdf.startswith(b'%PDF-')
        assert len(pdf) > 3000


# =============================================================================
# Descarga del boleto PDF (vista pública)
# =============================================================================


class TestDescargaPDF:
    def test_descarga_pdf_boleto_vendido(self, client, salida):
        pasaje = _crear_pasaje(salida)
        url = reverse('venta_online:descargar_pdf', args=[pasaje.codigo])
        resp = client.get(url)
        assert resp.status_code == 200
        assert resp['Content-Type'] == 'application/pdf'
        assert resp['Content-Disposition'] == f'attachment; filename="boleto-{pasaje.codigo}.pdf"'
        assert 'no-store' in resp['Cache-Control']
        assert resp.content.startswith(b'%PDF-')
        assert len(resp.content) > 3000

    def test_descarga_pdf_acepta_codigo_minusculas(self, client, salida):
        pasaje = _crear_pasaje(salida)
        url = reverse('venta_online:descargar_pdf', args=[pasaje.codigo.lower()])
        resp = client.get(url)
        assert resp.status_code == 200
        assert resp.content.startswith(b'%PDF-')

    def test_pdf_para_reserva_no_confirmada_da_404(self, client, salida):
        pasaje = _crear_pasaje(salida, estado='RESERVADO')
        url = reverse('venta_online:descargar_pdf', args=[pasaje.codigo])
        resp = client.get(url)
        assert resp.status_code == 404

    def test_pdf_para_reserva_vencida_expira_y_da_404(self, client, salida):
        pasaje = _crear_pasaje(salida, estado='RESERVADO')
        Pasaje.objects.filter(pk=pasaje.pk).update(fecha_limite_reserva=timezone.now() - timedelta(minutes=1))
        resp = client.get(reverse('venta_online:descargar_pdf', args=[pasaje.codigo]))
        assert resp.status_code == 404
        pasaje.refresh_from_db()
        assert pasaje.estado == 'ANULADO'

    @pytest.mark.parametrize('estado', ['ANULADO', 'POSTERGADO'])
    def test_pdf_para_estados_no_vendidos_da_404(self, client, salida, estado):
        pasaje = _crear_pasaje(salida, estado='VENDIDO')
        Pasaje.objects.filter(pk=pasaje.pk).update(estado=estado)
        resp = client.get(reverse('venta_online:descargar_pdf', args=[pasaje.codigo]))
        assert resp.status_code == 404

    def test_pdf_ignora_pasajes_de_taquilla(self, client, salida, user_boletero):
        pasaje = _crear_pasaje(salida, canal='TAQUILLA', codigo='VS-TAQUILLA', vendedor=user_boletero)
        resp = client.get(reverse('venta_online:descargar_pdf', args=[pasaje.codigo]))
        assert resp.status_code == 404

    def test_pdf_codigo_inexistente_da_404(self, client):
        resp = client.get(reverse('venta_online:descargar_pdf', args=['VS-NOEXISTE']))
        assert resp.status_code == 404

    def test_confirmacion_muestra_boton_pdf_solo_si_esta_vendido(self, client, salida):
        vendido = _crear_pasaje(salida, estado='VENDIDO')
        reservado = _crear_pasaje(salida, estado='RESERVADO')

        html_vendido = client.get(reverse('venta_online:detalle_reserva', args=[vendido.codigo])).content.decode()
        assert reverse('venta_online:descargar_pdf', args=[vendido.codigo]) in html_vendido
        assert 'Descargar boleto PDF' in html_vendido

        html_reservado = client.get(reverse('venta_online:detalle_reserva', args=[reservado.codigo])).content.decode()
        assert reverse('venta_online:descargar_pdf', args=[reservado.codigo]) not in html_reservado

    def test_ticket_imprimible_muestra_enlace_pdf_solo_si_esta_vendido(self, client, salida):
        vendido = _crear_pasaje(salida, estado='VENDIDO')
        reservado = _crear_pasaje(salida, estado='RESERVADO')

        html_vendido = client.get(reverse('venta_online:ticket', args=[vendido.codigo])).content.decode()
        assert reverse('venta_online:descargar_pdf', args=[vendido.codigo]) in html_vendido
        assert 'Descargar PDF' in html_vendido

        html_reservado = client.get(reverse('venta_online:ticket', args=[reservado.codigo])).content.decode()
        assert reverse('venta_online:descargar_pdf', args=[reservado.codigo]) not in html_reservado


# =============================================================================
# Servicios de abordaje y utilidades
# =============================================================================


class TestServiciosAbordaje:
    @pytest.mark.parametrize(
        'texto,esperado',
        [
            ('VS-AB12CD34', 'VS-AB12CD34'),
            ('vs-ab12cd34', 'VS-AB12CD34'),
            ('https://ventosur.pe/online/reserva/VS-AB12CD34/', 'VS-AB12CD34'),
            ('https://ventosur.pe/online/reserva/vs-ab12cd34/?x=1', 'VS-AB12CD34'),
            ('codigo VS-AB12CD34 por favor', 'VS-AB12CD34'),
            ('71234567', ''),
            ('VS-AB12CD3', ''),
            ('', ''),
            (None, ''),
        ],
    )
    def test_extraer_codigo_reserva(self, texto, esperado):
        assert extraer_codigo_reserva(texto) == esperado

    def test_evaluar_abordaje_vendido_ok(self, pasaje_vendido):
        assert evaluar_abordaje(pasaje_vendido) == (True, '')

    @pytest.mark.parametrize(
        'estado,texto',
        [
            ('RESERVADO', 'aún no está confirmada'),
            ('ANULADO', 'anulado'),
            ('POSTERGADO', 'postergado'),
        ],
    )
    def test_evaluar_abordaje_estados_no_validos(self, salida, estado, texto):
        pasaje = _crear_pasaje(salida, estado='VENDIDO')
        Pasaje.objects.filter(pk=pasaje.pk).update(estado=estado)
        pasaje.refresh_from_db()
        puede, motivo = evaluar_abordaje(pasaje)
        assert puede is False
        assert texto in motivo

    def test_evaluar_abordaje_ya_abordado(self, salida, user_boletero):
        pasaje = _crear_pasaje(salida)
        pasaje = registrar_abordaje(pasaje.id, user_boletero)
        puede, motivo = evaluar_abordaje(pasaje)
        assert puede is False
        assert 'ya fue registrado' in motivo

    def test_evaluar_abordaje_salida_cancelada_o_inactiva(self, salida):
        pasaje = _crear_pasaje(salida)
        Pasaje.objects.filter(pk=pasaje.pk).update(salida=salida)
        salida.estado = 'CANCELADA'
        salida.save()
        pasaje.refresh_from_db()
        puede, motivo = evaluar_abordaje(pasaje)
        assert puede is False
        assert 'cancelada' in motivo

        salida.estado = 'PROGRAMADA'
        salida.activo = False
        salida.save()
        pasaje.refresh_from_db()
        puede, motivo = evaluar_abordaje(pasaje)
        assert puede is False
        assert 'cancelada' in motivo

    def test_evaluar_abordaje_salida_finalizada(self, salida):
        pasaje = _crear_pasaje(salida)
        salida.estado = 'FINALIZADA'
        salida.save()
        pasaje.refresh_from_db()
        puede, motivo = evaluar_abordaje(pasaje)
        assert puede is False
        assert 'finalizó' in motivo

    def test_registrar_abordaje_servicio(self, salida, user_boletero):
        pasaje = _crear_pasaje(salida)
        antes = timezone.now()
        resultado = registrar_abordaje(pasaje.id, user_boletero)
        assert resultado.fecha_abordaje is not None
        assert resultado.fecha_abordaje >= antes
        assert resultado.abordado_por == user_boletero
        assert resultado.abordado is True

    def test_registrar_abordaje_duplicado_lanza_error(self, salida, user_boletero):
        pasaje = _crear_pasaje(salida)
        registrar_abordaje(pasaje.id, user_boletero)
        with pytest.raises(AbordajeError, match='ya fue registrado'):
            registrar_abordaje(pasaje.id, user_boletero)

    def test_revertir_abordaje_servicio(self, salida, user_boletero):
        pasaje = _crear_pasaje(salida)
        registrar_abordaje(pasaje.id, user_boletero)
        resultado = revertir_abordaje(pasaje.id)
        assert resultado.fecha_abordaje is None
        assert resultado.abordado_por is None

    def test_revertir_sin_abordaje_lanza_error(self, salida):
        pasaje = _crear_pasaje(salida)
        with pytest.raises(AbordajeError, match='no tiene un abordaje registrado'):
            revertir_abordaje(pasaje.id)


# =============================================================================
# Permisos y enlaces públicos/staff
# =============================================================================


class TestAccesoAbordaje:
    def test_anonimo_redirige_a_login(self, client):
        resp = client.get(reverse('pasajes:abordaje_salidas'))
        assert resp.status_code == 302
        assert reverse('login') in resp.url

    @pytest.mark.parametrize('fixture', ['user_admin', 'user_jefe', 'user_boletero'])
    def test_roles_autorizados_acceden(self, request, client, fixture, salida):
        usuario = request.getfixturevalue(fixture)
        _como(client, usuario)
        pasaje = _crear_pasaje(salida)
        assert client.get(reverse('pasajes:abordaje_salidas')).status_code == 200
        assert client.get(reverse('pasajes:abordaje_pasaje', args=[pasaje.id])).status_code == 200

    def test_rol_encomiendas_no_accede(self, client, user_encomiendas, salida):
        _como(client, user_encomiendas)
        pasaje = _crear_pasaje(salida)
        for url in (
            reverse('pasajes:abordaje_salidas'),
            reverse('pasajes:abordaje_pasaje', args=[pasaje.id]),
        ):
            resp = client.get(url)
            assert resp.status_code == 302
            assert resp.url == reverse('dashboard')

    def test_encomiendas_no_puede_registrar_abordaje_por_post(self, client, user_encomiendas, salida):
        _como(client, user_encomiendas)
        pasaje = _crear_pasaje(salida)
        url = reverse('pasajes:abordaje_pasaje', args=[pasaje.id])
        resp = client.post(url, {'accion': 'abordar'})
        assert resp.status_code == 302
        pasaje.refresh_from_db()
        assert pasaje.fecha_abordaje is None
        assert not AuditLog.objects.filter(accion=AuditLog.ACCION_ABORDAJE).exists()

    def test_menu_staff_muestra_enlace_abordaje(self, client, user_boletero):
        _como(client, user_boletero)
        resp = client.get(reverse('dashboard'))
        assert reverse('pasajes:abordaje_salidas') in resp.content.decode()

    def test_confirmacion_publica_muestra_enlace_abordaje_solo_a_staff(self, client, salida, user_boletero):
        pasaje = _crear_pasaje(salida, estado='VENDIDO')
        url_publica = reverse('venta_online:detalle_reserva', args=[pasaje.codigo])
        url_abordaje = reverse('pasajes:abordaje_pasaje', args=[pasaje.id])

        html_anon = client.get(url_publica).content.decode()
        assert 'Verificar abordaje (staff)' not in html_anon
        assert url_abordaje not in html_anon

        _como(client, user_boletero)
        html_staff = client.get(url_publica).content.decode()
        assert 'Verificar abordaje (staff)' in html_staff
        assert url_abordaje in html_staff

    def test_confirmacion_publica_no_muestra_enlace_abordaje_a_encomiendas(self, client, salida, user_encomiendas):
        pasaje = _crear_pasaje(salida, estado='VENDIDO')
        _como(client, user_encomiendas)
        html = client.get(reverse('venta_online:detalle_reserva', args=[pasaje.codigo])).content.decode()
        assert 'Verificar abordaje (staff)' not in html

    def test_confirmacion_publica_no_muestra_enlace_si_esta_anulado(self, client, salida, user_boletero):
        pasaje = _crear_pasaje(salida, estado='VENDIDO')
        Pasaje.objects.filter(pk=pasaje.pk).update(estado='ANULADO')
        _como(client, user_boletero)
        html = client.get(reverse('venta_online:detalle_reserva', args=[pasaje.codigo])).content.decode()
        assert 'Verificar abordaje (staff)' not in html


# =============================================================================
# Búsqueda y panel de salidas próximas
# =============================================================================


class TestBusquedaAbordaje:
    def test_busqueda_por_codigo_redirige_al_detalle(self, client, user_boletero, salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida)
        resp = client.get(reverse('pasajes:abordaje_salidas'), {'q': pasaje.codigo})
        assert resp.status_code == 302
        assert resp.url == reverse('pasajes:abordaje_pasaje', args=[pasaje.id])

    def test_busqueda_por_codigo_minusculas(self, client, user_boletero, salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida)
        resp = client.get(reverse('pasajes:abordaje_salidas'), {'q': pasaje.codigo.lower()})
        assert resp.status_code == 302
        assert resp.url == reverse('pasajes:abordaje_pasaje', args=[pasaje.id])

    def test_busqueda_por_url_escaneada(self, client, user_boletero, salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida)
        url = f'https://ventosur.pe/online/reserva/{pasaje.codigo.lower()}/?utm=qr'
        resp = client.get(reverse('pasajes:abordaje_salidas'), {'q': url})
        assert resp.status_code == 302
        assert resp.url == reverse('pasajes:abordaje_pasaje', args=[pasaje.id])

    def test_busqueda_codigo_inexistente_muestra_error(self, client, user_boletero):
        _como(client, user_boletero)
        resp = client.get(reverse('pasajes:abordaje_salidas'), {'q': 'VS-AAAAAAAA'})
        assert resp.status_code == 200
        html = resp.content.decode()
        assert 'No encontramos ningún boleto con el código VS-AAAAAAAA' in html

    @pytest.mark.parametrize('q', ['ABC', '123', 'VS-AB12', '712345678'])
    def test_busqueda_formato_invalido_muestra_error(self, client, user_boletero, q):
        _como(client, user_boletero)
        resp = client.get(reverse('pasajes:abordaje_salidas'), {'q': q})
        assert resp.status_code == 200
        assert 'Ingresa un código VS-XXXXXXXX' in resp.content.decode()

    def test_busqueda_por_dni_unico_redirige(self, client, user_boletero, salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida, dni='76543210')
        resp = client.get(reverse('pasajes:abordaje_salidas'), {'q': '76543210'})
        assert resp.status_code == 302
        assert resp.url == reverse('pasajes:abordaje_pasaje', args=[pasaje.id])

    def test_busqueda_por_dni_con_varios_boletos_lista_resultados(self, client, user_boletero, salida):
        _como(client, user_boletero)
        primero = _crear_pasaje(salida, dni='76543210', nombre='Ana Primera')
        segundo = _crear_pasaje(salida, dni='76543210', nombre='Luis Segundo')
        resp = client.get(reverse('pasajes:abordaje_salidas'), {'q': '76543210'})
        assert resp.status_code == 200
        assert [p.id for p in resp.context['resultados_dni']] == [primero.id, segundo.id]
        html = resp.content.decode()
        assert 'Se encontraron 2 boletos para el DNI 76543210' in html
        assert reverse('pasajes:abordaje_pasaje', args=[primero.id]) in html
        assert reverse('pasajes:abordaje_pasaje', args=[segundo.id]) in html

    def test_busqueda_por_dni_sin_boletos(self, client, user_boletero):
        _como(client, user_boletero)
        resp = client.get(reverse('pasajes:abordaje_salidas'), {'q': '70000000'})
        assert resp.status_code == 200
        html = resp.content.decode()
        assert 'No hay boletos activos para el DNI 70000000' in html

    def test_busqueda_por_dni_ignora_anulados_y_postergados(self, client, user_boletero, salida):
        _como(client, user_boletero)
        anulado = _crear_pasaje(salida, dni='76543210', estado='VENDIDO')
        Pasaje.objects.filter(pk=anulado.pk).update(estado='ANULADO')
        resp = client.get(reverse('pasajes:abordaje_salidas'), {'q': '76543210'})
        assert resp.status_code == 200
        assert resp.context['resultados_dni'] == []

    def test_panel_salidas_muestra_conteos(self, client, user_boletero, salida, user_admin):
        _como(client, user_boletero)
        vendido_1 = _crear_pasaje(salida, estado='VENDIDO')
        _crear_pasaje(salida, estado='VENDIDO')
        _crear_pasaje(salida, estado='RESERVADO')
        registrar_abordaje(vendido_1.id, user_admin)

        resp = client.get(reverse('pasajes:abordaje_salidas'))
        assert resp.status_code == 200
        fila = next(s for s in resp.context['salidas'] if s.id == salida.id)
        assert fila.total_vendidos == 2
        assert fila.total_abordados == 1
        assert fila.total_reservados == 1
        assert fila.pendientes_abordaje == 1
        html = resp.content.decode()
        assert 'Verificación de abordaje' in html
        assert reverse('pasajes:manifiesto', args=[salida.id]) in html

    def test_panel_salidas_excluye_canceladas_y_antiguas(self, client, user_boletero, salida):
        _como(client, user_boletero)
        cancelada = _salida_extra(salida, horas=5, estado='CANCELADA')
        finalizada = _salida_extra(salida, horas=5, estado='FINALIZADA')
        antigua = _salida_extra(salida, horas=2, estado='PROGRAMADA')
        Salida.objects.filter(pk=antigua.pk).update(fecha_hora_salida=timezone.now() - timedelta(hours=7))
        en_curso = _salida_extra(salida, horas=3, estado='EN_CURSO')

        resp = client.get(reverse('pasajes:abordaje_salidas'))
        ids = [s.id for s in resp.context['salidas']]
        assert cancelada.id not in ids
        assert finalizada.id not in ids
        assert antigua.id not in ids
        assert en_curso.id in ids

    def test_panel_sin_salidas_muestra_mensaje(self, client, user_boletero):
        _como(client, user_boletero)
        resp = client.get(reverse('pasajes:abordaje_salidas'))
        assert resp.status_code == 200
        assert 'No hay salidas próximas' in resp.content.decode()


# =============================================================================
# Detalle, registro y reversión de abordaje
# =============================================================================


class TestAbordajeDetalle:
    def test_detalle_vendido_apto_muestra_datos_completos_y_boton(self, client, user_boletero, salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida, dni='71234567', nombre='Rosa Quispe')
        resp = client.get(reverse('pasajes:abordaje_pasaje', args=[pasaje.id]))
        assert resp.status_code == 200
        html = resp.content.decode()
        assert resp.context['puede_abordar'] is True
        assert 'Boleto válido para abordar' in html
        assert 'Confirmar abordaje' in html
        assert 'Rosa Quispe' in html
        assert '71234567' in html  # el staff sí ve el DNI completo
        assert pasaje.codigo in html
        assert 'Abordaje registrado' not in html

    def test_detalle_pasaje_inexistente_da_404(self, client, user_boletero):
        _como(client, user_boletero)
        resp = client.get(reverse('pasajes:abordaje_pasaje', args=[999999]))
        assert resp.status_code == 404

    def test_registrar_abordaje_post(self, client, user_boletero, salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida)
        url = reverse('pasajes:abordaje_pasaje', args=[pasaje.id])
        antes = timezone.now()
        resp = client.post(url, {'accion': 'abordar'})
        assert resp.status_code == 302
        assert resp.url == url
        pasaje.refresh_from_db()
        assert pasaje.fecha_abordaje is not None
        assert pasaje.fecha_abordaje >= antes
        assert pasaje.abordado_por == user_boletero

        log = AuditLog.objects.get(accion=AuditLog.ACCION_ABORDAJE)
        assert log.usuario == user_boletero
        assert log.usuario_username == 'boletero_test'
        assert log.entidad == 'Pasaje'
        assert log.entidad_id == str(pasaje.pk)
        assert log.datos['pasaje_id'] == pasaje.pk
        assert log.datos['codigo'] == pasaje.codigo
        assert log.datos['asiento_numero'] == pasaje.asiento.numero
        assert log.datos['pasajero_nombre'] == pasaje.pasajero_nombre
        assert log.datos['salida_id'] == salida.id
        assert log.datos['canal'] == 'WEB'
        assert log.datos['fecha_abordaje']

        html = client.get(url).content.decode()
        assert 'Abordaje registrado.' in html
        assert 'Confirmar abordaje' not in html
        assert 'boletero_test' in html

    def test_registrar_abordaje_es_idempotente_y_no_duplica_auditoria(self, client, user_jefe, user_boletero, salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida)
        url = reverse('pasajes:abordaje_pasaje', args=[pasaje.id])
        client.post(url, {'accion': 'abordar'})
        pasaje.refresh_from_db()
        primera_fecha = pasaje.fecha_abordaje
        primer_usuario = pasaje.abordado_por

        # Segundo intento, ahora con otro usuario
        _como(client, user_jefe)
        resp = client.post(url, {'accion': 'abordar'}, follow=True)
        assert resp.status_code == 200
        pasaje.refresh_from_db()
        assert pasaje.fecha_abordaje == primera_fecha
        assert pasaje.abordado_por == primer_usuario
        assert AuditLog.objects.filter(accion=AuditLog.ACCION_ABORDAJE).count() == 1
        assert 'ya fue registrado' in resp.content.decode()

    @pytest.mark.parametrize('estado', ['RESERVADO', 'ANULADO', 'POSTERGADO'])
    def test_no_se_puede_abordar_estado_invalido(self, client, user_boletero, salida, estado):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida, estado='VENDIDO')
        Pasaje.objects.filter(pk=pasaje.pk).update(
            estado=estado, fecha_limite_reserva=timezone.now() + timedelta(minutes=20)
        )
        url = reverse('pasajes:abordaje_pasaje', args=[pasaje.id])
        resp = client.post(url, {'accion': 'abordar'}, follow=True)
        assert resp.status_code == 200
        pasaje.refresh_from_db()
        assert pasaje.fecha_abordaje is None
        assert not AuditLog.objects.filter(accion=AuditLog.ACCION_ABORDAJE).exists()
        html = resp.content.decode()
        assert 'No válido para abordar' in html
        assert 'Confirmar abordaje' not in html

    def test_reserva_vencida_se_anula_al_verificar(self, client, user_boletero, salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida, estado='RESERVADO')
        Pasaje.objects.filter(pk=pasaje.pk).update(fecha_limite_reserva=timezone.now() - timedelta(minutes=1))
        resp = client.get(reverse('pasajes:abordaje_pasaje', args=[pasaje.id]))
        assert resp.status_code == 200
        pasaje.refresh_from_db()
        assert pasaje.estado == 'ANULADO'
        html = resp.content.decode()
        assert 'No válido para abordar' in html
        assert 'anulado' in html.lower()

    def test_reserva_vigente_muestra_aviso_no_confirmada(self, client, user_boletero, salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida, estado='RESERVADO')
        resp = client.get(reverse('pasajes:abordaje_pasaje', args=[pasaje.id]))
        html = resp.content.decode()
        assert resp.context['puede_abordar'] is False
        assert 'aún no está confirmada' in html
        assert 'Confirmar abordaje' not in html

    @pytest.mark.parametrize('estado_salida', ['PROGRAMADA', 'EN_CURSO'])
    def test_abordaje_permitido_en_salida_programada_o_en_curso(self, salida, estado_salida, user_boletero):
        salida.estado = estado_salida
        salida.save()
        pasaje = _crear_pasaje(salida)
        puede, motivo = evaluar_abordaje(pasaje)
        assert puede is True
        assert motivo == ''

    @pytest.mark.parametrize('estado_salida', ['CANCELADA', 'FINALIZADA'])
    def test_abordaje_bloqueado_si_salida_cancelada_o_finalizada(self, client, user_boletero, salida, estado_salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida)
        salida.estado = estado_salida
        salida.save()
        url = reverse('pasajes:abordaje_pasaje', args=[pasaje.id])
        resp = client.post(url, {'accion': 'abordar'}, follow=True)
        assert resp.status_code == 200
        pasaje.refresh_from_db()
        assert pasaje.fecha_abordaje is None
        assert not AuditLog.objects.filter(accion=AuditLog.ACCION_ABORDAJE).exists()
        assert 'No válido para abordar' in resp.content.decode()

    def test_accion_post_invalida(self, client, user_boletero, salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida)
        url = reverse('pasajes:abordaje_pasaje', args=[pasaje.id])
        resp = client.post(url, {'accion': 'otra'}, follow=True)
        assert resp.status_code == 200
        assert 'Acción de abordaje no válida' in resp.content.decode()
        pasaje.refresh_from_db()
        assert pasaje.fecha_abordaje is None

    def test_boletero_no_puede_revertir_abordaje(self, client, user_boletero, salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida)
        pasaje = registrar_abordaje(pasaje.id, user_boletero)
        fecha_original = pasaje.fecha_abordaje
        url = reverse('pasajes:abordaje_pasaje', args=[pasaje.id])
        resp = client.post(url, {'accion': 'revertir'}, follow=True)
        assert resp.status_code == 200
        assert 'Solo ADMIN o JEFE pueden revertir' in resp.content.decode()
        pasaje.refresh_from_db()
        assert pasaje.fecha_abordaje == fecha_original
        assert pasaje.abordado_por == user_boletero
        assert not AuditLog.objects.filter(accion=AuditLog.ACCION_REVERTIR_ABORDAJE).exists()

    def test_boletero_no_ve_boton_revertir(self, client, user_boletero, salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida)
        registrar_abordaje(pasaje.id, user_boletero)
        html = client.get(reverse('pasajes:abordaje_pasaje', args=[pasaje.id])).content.decode()
        assert 'Revertir abordaje' not in html
        assert 'solicita a un ADMIN o JEFE' in html

    @pytest.mark.parametrize('fixture', ['user_admin', 'user_jefe'])
    def test_admin_o_jefe_revierte_abordaje(self, request, client, fixture, salida, user_boletero):
        usuario = request.getfixturevalue(fixture)
        pasaje = _crear_pasaje(salida)
        pasaje = registrar_abordaje(pasaje.id, user_boletero)

        _como(client, usuario)
        url = reverse('pasajes:abordaje_pasaje', args=[pasaje.id])
        resp = client.post(url, {'accion': 'revertir'}, follow=True)
        assert resp.status_code == 200
        pasaje.refresh_from_db()
        assert pasaje.fecha_abordaje is None
        assert pasaje.abordado_por is None
        assert 'Abordaje revertido' in resp.content.decode()

        log = AuditLog.objects.get(accion=AuditLog.ACCION_REVERTIR_ABORDAJE)
        assert log.usuario == usuario
        assert log.entidad == 'Pasaje'
        assert log.entidad_id == str(pasaje.pk)
        assert log.datos['codigo'] == pasaje.codigo
        assert log.datos['fecha_abordaje_anterior']
        assert log.datos['abordado_por_anterior'] == user_boletero.username

    def test_revertir_sin_abordaje_muestra_error(self, client, user_admin, salida):
        _como(client, user_admin)
        pasaje = _crear_pasaje(salida)
        url = reverse('pasajes:abordaje_pasaje', args=[pasaje.id])
        resp = client.post(url, {'accion': 'revertir'}, follow=True)
        assert resp.status_code == 200
        assert 'no tiene un abordaje registrado' in resp.content.decode()
        assert not AuditLog.objects.filter(accion=AuditLog.ACCION_REVERTIR_ABORDAJE).exists()

    def test_pasaje_abordado_no_se_puede_anular_ni_postergar(self, client, user_boletero, salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida)
        pasaje = registrar_abordaje(pasaje.id, user_boletero)
        assert pasaje.puede_anular_o_postergar is False

        resp = client.post(reverse('pasajes:anular_pasaje', args=[pasaje.id]), follow=True)
        assert resp.status_code == 200
        assert 'No se puede anular' in resp.content.decode()
        pasaje.refresh_from_db()
        assert pasaje.estado == 'VENDIDO'
        assert not AuditLog.objects.filter(accion=AuditLog.ACCION_ANULAR_PASAJE).exists()

        resp = client.get(reverse('pasajes:postergar_pasaje', args=[pasaje.id]))
        assert resp.status_code == 302
        assert resp.url == reverse('pasajes:lista_pasajes')


# =============================================================================
# Integración con listados de staff, manifiesto y auditoría
# =============================================================================


class TestIntegracionStaff:
    def test_lista_boletos_muestra_badge_y_acciones_de_abordaje(self, client, user_boletero, salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida, estado='VENDIDO')
        html = client.get(reverse('pasajes:lista_pasajes')).content.decode()
        assert reverse('pasajes:abordaje_pasaje', args=[pasaje.id]) in html
        assert 'Abordaje' in html
        assert reverse('venta_online:descargar_pdf', args=[pasaje.codigo]) in html
        assert 'Abordado' not in html

        pasaje = registrar_abordaje(pasaje.id, user_boletero)
        html = client.get(reverse('pasajes:lista_pasajes')).content.decode()
        assert f'Abordado {timezone.localtime(pasaje.fecha_abordaje):%H:%M}' in html

    def test_lista_boletos_reservado_no_muestra_pdf_pero_si_abordaje(self, client, user_boletero, salida):
        _como(client, user_boletero)
        pasaje = _crear_pasaje(salida, estado='RESERVADO')
        html = client.get(reverse('pasajes:lista_pasajes')).content.decode()
        assert reverse('pasajes:abordaje_pasaje', args=[pasaje.id]) in html
        assert reverse('venta_online:descargar_pdf', args=[pasaje.codigo]) not in html

    def test_manifiesto_muestra_columna_y_resumen_de_abordaje(self, client, user_boletero, salida):
        _como(client, user_boletero)
        abordado = _crear_pasaje(salida, nombre='Ana Abordada')
        _crear_pasaje(salida, nombre='Luis Pendiente')
        registrar_abordaje(abordado.id, user_boletero)

        resp = client.get(reverse('pasajes:manifiesto', args=[salida.id]))
        assert resp.status_code == 200
        assert resp.context['total_abordados'] == 1
        html = resp.content.decode()
        assert 'Abordaje:' in html
        assert '1 / 2 pasajeros' in html
        assert 'Abordaje' in html
        assert 'Pendiente' in html
        assert timezone.localtime(abordado.fecha_abordaje).strftime('%H:%M') in html

    def test_auditoria_badges_e_iconos_de_abordaje(self):
        assert AuditLog(accion=AuditLog.ACCION_ABORDAJE).accion_badge == 'success'
        assert AuditLog(accion=AuditLog.ACCION_ABORDAJE).accion_icono == 'qr-code'
        assert AuditLog(accion=AuditLog.ACCION_REVERTIR_ABORDAJE).accion_badge == 'warning'
        assert AuditLog(accion=AuditLog.ACCION_REVERTIR_ABORDAJE).accion_icono == 'arrow-counterclockwise'
        acciones = dict(AuditLog.ACCIONES)
        assert acciones[AuditLog.ACCION_ABORDAJE] == 'Abordaje registrado'
        assert acciones[AuditLog.ACCION_REVERTIR_ABORDAJE] == 'Abordaje revertido'

    def test_vista_auditoria_filtra_por_abordaje(self, client, admin_client, user_admin, user_boletero, salida):
        pasaje = _crear_pasaje(salida)
        _como(client, user_boletero)
        client.post(reverse('pasajes:abordaje_pasaje', args=[pasaje.id]), {'accion': 'abordar'})

        _como(admin_client, user_admin)
        resp = admin_client.get(reverse('auditoria:lista'), {'accion': AuditLog.ACCION_ABORDAJE})
        assert resp.status_code == 200
        html = resp.content.decode()
        assert 'Abordaje registrado' in html
        assert 'boletero_test' in html

    def test_admin_pasaje_muestra_abordaje_solo_lectura(self, admin_client, user_admin, salida, user_boletero):
        pasaje = _crear_pasaje(salida)
        pasaje = registrar_abordaje(pasaje.id, user_boletero)
        url = reverse('admin:pasajes_pasaje_change', args=[pasaje.id])
        resp = admin_client.get(url)
        assert resp.status_code == 200
        html = resp.content.decode()
        assert 'fecha_abordaje' in html
        assert 'abordado_por' in html
        # No debe existir input editable para los campos de abordaje
        assert 'name="fecha_abordaje"' not in html
        assert 'name="abordado_por"' not in html

    def test_enmascarar_dni_sigue_funcionando_para_el_pdf(self):
        assert enmascarar_dni('71234567') == '71****67'
        assert enmascarar_dni('123') == '****'


# =============================================================================
# Separación de layout público (comprador) vs layout interno (staff)
# =============================================================================


class TestLayoutPublicoVsStaff:
    def test_landing_publica_anonima_solo_muestra_navegacion_publica(self, client):
        resp = client.get(reverse('venta_online:inicio'))
        assert resp.status_code == 200
        html = resp.content.decode()
        assert 'Comprar Pasajes' in html
        assert 'Consultar mi reserva' in html
        assert 'Rastrear Encomienda' in html
        # El acceso del personal no se anuncia en el sitio público
        assert 'Acceso personal' not in html
        assert 'Acceso staff' not in html
        assert f'href="{reverse("login")}"' not in html
        assert reverse('login') not in html
        assert 'Iniciar Sesión' not in html

        # Nada del sistema administrativo debe aparecer en el sitio público
        for url_name in (
            'pasajes:salidas',
            'flota:lista_buses',
            'finanzas:cierre_caja',
            'finanzas:reportes',
            'usuarios:lista_usuarios',
            'auditoria:lista',
            'encomiendas:lista',
        ):
            assert f'href="{reverse(url_name)}"' not in html, url_name
        for texto in ('Cierre de Caja', 'Reportes', 'Usuarios', 'Auditoría', 'Dashboard de Flota'):
            assert texto not in html, texto

    def test_landing_publica_con_admin_no_expone_menu_interno(self, client, user_admin):
        _como(client, user_admin)
        resp = client.get(reverse('venta_online:inicio'))
        assert resp.status_code == 200
        html = resp.content.decode()
        assert 'Comprar Pasajes' in html
        assert 'Panel interno' not in html
        assert f'href="{reverse("dashboard")}"' not in html
        assert user_admin.username not in html

        for url_name in (
            'pasajes:salidas',
            'pasajes:abordaje_salidas',
            'flota:lista_buses',
            'finanzas:cierre_caja',
            'finanzas:reportes',
            'usuarios:lista_usuarios',
            'auditoria:lista',
        ):
            assert f'href="{reverse(url_name)}"' not in html, url_name

    def test_confirmacion_publica_con_admin_mantiene_layout_publico(self, client, user_admin, salida):
        _como(client, user_admin)
        pasaje = _crear_pasaje(salida, estado='VENDIDO')
        html = client.get(reverse('venta_online:detalle_reserva', args=[pasaje.codigo])).content.decode()
        assert 'Panel interno' not in html
        assert 'Verificar abordaje (staff)' in html
        assert f'href="{reverse("pasajes:abordaje_pasaje", args=[pasaje.id])}"' in html
        assert f'href="{reverse("pasajes:lista_pasajes")}"' not in html
        assert f'href="{reverse("auditoria:lista")}"' not in html
        assert f'href="{reverse("finanzas:reportes")}"' not in html

    def test_consulta_y_seguimiento_publicos_con_admin_no_muestran_menu_interno(self, client, user_admin):
        _como(client, user_admin)
        for url in (reverse('venta_online:consulta'), reverse('seguimiento_publico')):
            html = client.get(url).content.decode()
            assert 'Panel interno' not in html
            assert f'href="{reverse("dashboard")}"' not in html
            assert f'href="{reverse("pasajes:salidas")}"' not in html
            assert f'href="{reverse("flota:lista_buses")}"' not in html
            assert f'href="{reverse("auditoria:lista")}"' not in html

    def test_panel_staff_muestra_menu_interno_y_enlace_al_sitio_publico(self, client, user_admin):
        _como(client, user_admin)
        html = client.get(reverse('dashboard')).content.decode()
        assert f'href="{reverse("pasajes:salidas")}"' in html
        assert f'href="{reverse("pasajes:abordaje_salidas")}"' in html
        assert f'href="{reverse("flota:lista_buses")}"' in html
        assert f'href="{reverse("finanzas:cierre_caja")}"' in html
        assert f'href="{reverse("finanzas:reportes")}"' in html
        assert f'href="{reverse("usuarios:lista_usuarios")}"' in html
        assert f'href="{reverse("auditoria:lista")}"' in html
        assert 'Ver sitio público' in html
        assert reverse('venta_online:inicio') in html
        assert 'Comprar Pasajes' not in html
        assert 'Rastrear Encomienda' not in html

    def test_login_staff_no_muestra_menu_interno(self, client):
        resp = client.get(reverse('login'))
        assert resp.status_code == 200
        html = resp.content.decode()
        assert 'Acceso de personal' in html
        assert 'Volver a la tienda de pasajes' not in html
        assert f'href="{reverse("venta_online:inicio")}"' in html
        assert f'href="{reverse("dashboard")}"' not in html
        assert f'href="{reverse("pasajes:salidas")}"' not in html
        assert f'href="{reverse("auditoria:lista")}"' not in html
        assert f'href="{reverse("finanzas:reportes")}"' not in html

    def test_raiz_sin_login_muestra_la_tienda_publica(self, client):
        resp = client.get(reverse('home'))
        assert resp.status_code == 302
        assert resp.url == reverse('venta_online:inicio')

        resp = client.get(reverse('home'), follow=True)
        assert resp.status_code == 200
        html = resp.content.decode()
        assert 'Viaja seguro con VentoSur' in html
        assert 'Comprar Pasajes' in html
        assert 'Acceso personal' not in html
        assert f'href="{reverse("login")}"' not in html
        assert reverse('login') not in html
        assert 'Cierre de Caja' not in html
        assert f'href="{reverse("auditoria:lista")}"' not in html

    def test_raiz_con_admin_logueado_sigue_siendo_tienda_publica(self, client, user_admin):
        _como(client, user_admin)
        resp = client.get(reverse('home'))
        assert resp.status_code == 302
        assert resp.url == reverse('venta_online:inicio')

        html = client.get(reverse('home'), follow=True).content.decode()
        assert 'Comprar Pasajes' in html
        assert 'Panel interno' not in html
        assert f'href="{reverse("dashboard")}"' not in html
        assert f'href="{reverse("pasajes:salidas")}"' not in html
        assert f'href="{reverse("finanzas:reportes")}"' not in html

    def test_panel_interno_esta_en_panel_y_requiere_login(self, client):
        assert reverse('dashboard') == '/panel/'
        resp = client.get(reverse('dashboard'))
        assert resp.status_code == 302
        assert resp.url.startswith(reverse('login'))
        assert f'next={reverse("dashboard")}' in resp.url

    def test_login_exitoso_entra_al_panel(self, client, user_boletero):
        resp = client.post(reverse('login'), {'username': 'boletero_test', 'password': 'testpass123'})
        assert resp.status_code == 302
        assert resp.url == reverse('dashboard')
        assert resp.url == '/panel/'
