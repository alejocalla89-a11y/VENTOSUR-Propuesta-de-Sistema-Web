"""
Tests del módulo de auditoría: modelo, servicios, señales, vista, exportación
y registro generado por los flujos de negocio.
"""

import csv
import io
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from auditoria.models import AuditLog
from auditoria.services import (
    calcular_cambios,
    normalizar_datos,
    obtener_ip,
    registrar_auditoria,
    snapshot,
)
from flota.models import Ruta, Salida
from pasajes.models import Pasaje

pytestmark = pytest.mark.django_db


def _logs(accion=None):
    qs = AuditLog.objects.all()
    if accion:
        qs = qs.filter(accion=accion)
    return qs


# =============================================================================
# Modelo y servicios
# =============================================================================


class TestAuditLogModel:
    def test_crear_registro(self, user_admin):
        log = registrar_auditoria(
            usuario=user_admin,
            accion=AuditLog.ACCION_CREAR,
            entidad='Agencia',
            entidad_id='7',
            descripcion='Agencia creada',
            datos={'nombre': 'Terminal'},
        )
        assert log is not None
        assert log.usuario == user_admin
        assert log.usuario_username == 'admin_test'
        assert log.entidad == 'Agencia'
        assert log.entidad_id == '7'
        assert log.datos == {'nombre': 'Terminal'}

    def test_registro_inmutable(self, user_admin):
        log = registrar_auditoria(usuario=user_admin, accion=AuditLog.ACCION_CREAR, descripcion='x')
        log.descripcion = 'modificado'
        with pytest.raises(ValueError, match='inmutables'):
            log.save()
        log.refresh_from_db()
        assert log.descripcion == 'x'

    def test_str_badge_icono_y_json(self, user_admin):
        log = registrar_auditoria(
            usuario=user_admin,
            accion=AuditLog.ACCION_LOGIN_FALLIDO,
            descripcion='Fallo',
            datos={'usuario': 'x'},
        )
        assert 'admin_test' in str(log)
        assert 'Intento de login fallido' in str(log)
        assert log.accion_badge == 'danger'
        assert log.accion_icono == 'exclamation-triangle'
        assert '"usuario": "x"' in log.datos_json

    def test_orden_por_fecha_descendente(self, user_admin):
        primero = registrar_auditoria(usuario=user_admin, accion=AuditLog.ACCION_CREAR, descripcion='primero')
        segundo = registrar_auditoria(usuario=user_admin, accion=AuditLog.ACCION_EDITAR, descripcion='segundo')
        assert list(AuditLog.objects.all()) == [segundo, primero]


class TestServiciosAuditoria:
    def test_normalizar_datos_convierte_tipos(self):
        class Objeto:
            def __str__(self):
                return 'objeto'

        datos = {
            'decimal': Decimal('12.50'),
            'fecha': timezone.localdate(),
            'momento': timezone.now(),
            'modelo': None,
            'lista': (Decimal('1.00'), {'anidado': Decimal('2.00')}),
            'conjunto': {'b'},
            'objeto': Objeto(),
        }
        normalizado = normalizar_datos(datos)
        assert normalizado['decimal'] == '12.50'
        assert isinstance(normalizado['fecha'], str)
        assert isinstance(normalizado['momento'], str)
        assert normalizado['lista'][0] == '1.00'
        assert normalizado['lista'][1] == {'anidado': '2.00'}
        assert normalizado['conjunto'] == ['b']
        assert normalizado['objeto'] == 'objeto'
        assert normalizar_datos(None) == {}

    def test_snapshot_y_calcular_cambios(self, ruta_jul_cusco):
        antes = snapshot(ruta_jul_cusco, ('origen', 'precio_pasaje', 'duracion_horas', 'activo'))
        assert antes['origen'] == ruta_jul_cusco.origen_id
        assert antes['precio_pasaje'] == '45.00'

        ruta_jul_cusco.precio_pasaje = Decimal('50.00')
        despues = snapshot(ruta_jul_cusco, ('origen', 'precio_pasaje', 'duracion_horas', 'activo'))
        cambios = calcular_cambios(antes, despues)
        assert cambios == {'precio_pasaje': {'antes': '45.00', 'despues': '50.00'}}

    def test_obtener_ip(self, rf):
        request = rf.get('/', REMOTE_ADDR='10.0.0.5')
        assert obtener_ip(request) == '10.0.0.5'
        request = rf.get('/', REMOTE_ADDR='10.0.0.5', HTTP_X_FORWARDED_FOR='203.0.113.7, 10.0.0.5')
        assert obtener_ip(request) == '203.0.113.7'
        request = rf.get(
            '/',
            REMOTE_ADDR='10.0.0.5',
            HTTP_X_REAL_IP='203.0.113.9',
            HTTP_X_FORWARDED_FOR='10.0.0.1',
        )
        assert obtener_ip(request) == '203.0.113.9'
        request = rf.get('/', REMOTE_ADDR='no-es-ip')
        assert obtener_ip(request) is None
        assert obtener_ip(None) is None

    def test_registrar_usa_ip_y_user_agent(self, rf, user_admin):
        request = rf.post(
            '/',
            HTTP_USER_AGENT='NavegadorPrueba/1.0',
            HTTP_X_FORWARDED_FOR='203.0.113.7',
            REMOTE_ADDR='10.0.0.5',
        )
        request.user = user_admin
        log = registrar_auditoria(request, accion=AuditLog.ACCION_CREAR, entidad='Agencia', entidad_id=1)
        assert log.usuario == user_admin
        assert str(log.ip) == '203.0.113.7'
        assert log.user_agent == 'NavegadorPrueba/1.0'
        assert log.descripcion == 'Crear Agencia'

    def test_registrar_anonimo_y_user_agent_largo(self, rf):
        request = rf.get('/', HTTP_USER_AGENT='x' * 400)
        log = registrar_auditoria(
            request,
            accion=AuditLog.ACCION_LOGIN_FALLIDO,
            usuario_username='intruso',
            descripcion='Fallo de login',
        )
        assert log.usuario is None
        assert log.usuario_username == 'intruso'
        assert len(log.user_agent) == 255

    def test_registrar_no_interrumpe_si_falla(self, caplog):
        with patch.object(AuditLog.objects, 'create', side_effect=RuntimeError('db caída')):
            with caplog.at_level('ERROR', logger='apps.auditoria'):
                resultado = registrar_auditoria(accion=AuditLog.ACCION_CREAR, descripcion='x')
        assert resultado is None
        assert 'No se pudo registrar el evento de auditoría' in caplog.text


# =============================================================================
# Señales de autenticación
# =============================================================================


class TestSignalsAutenticacion:
    def test_login_exitoso(self, client, user_boletero):
        resp = client.post(
            reverse('login'),
            {'username': 'boletero_test', 'password': 'testpass123'},
            HTTP_USER_AGENT='TestBrowser',
            HTTP_X_FORWARDED_FOR='198.51.100.20',
        )
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_LOGIN).get()
        assert log.usuario == user_boletero
        assert log.usuario_username == 'boletero_test'
        assert log.datos == {'rol': 'BOLETERO'}
        assert str(log.ip) == '198.51.100.20'
        assert log.user_agent == 'TestBrowser'

    def test_login_fallido(self, client):
        resp = client.post(reverse('login'), {'username': 'fantasma', 'password': 'mala'})
        assert resp.status_code == 200
        log = _logs(AuditLog.ACCION_LOGIN_FALLIDO).get()
        assert log.usuario is None
        assert log.usuario_username == 'fantasma'
        assert log.datos == {'username': 'fantasma'}
        assert 'fantasma' in log.descripcion

    def test_logout(self, client, user_boletero):
        client.force_login(user_boletero)
        resp = client.post(reverse('logout'))
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_LOGOUT).get()
        assert log.usuario == user_boletero
        assert log.usuario_username == 'boletero_test'


# =============================================================================
# Vista de auditoría: permisos, filtros y exportación
# =============================================================================


class TestVistaAuditoria:
    def test_anonimo_redirige_a_login(self, client):
        resp = client.get(reverse('auditoria:lista'))
        assert resp.status_code == 302
        assert reverse('login') in resp.url

    @pytest.mark.parametrize('fixture', ['user_boletero', 'user_jefe', 'user_encomiendas'])
    def test_roles_no_admin_no_acceden(self, request, client, fixture):
        user = request.getfixturevalue(fixture)
        client.force_login(user)
        resp = client.get(reverse('auditoria:lista'))
        assert resp.status_code == 302
        assert resp.url == reverse('dashboard')

    def test_admin_accede_y_ve_enlace_navbar(self, admin_client):
        resp = admin_client.get(reverse('auditoria:lista'))
        assert resp.status_code == 200
        assert 'auditoria/lista.html' in [t.name for t in resp.templates]
        assert reverse('auditoria:lista').encode() in resp.content

    def test_no_admin_no_ve_enlace_navbar(self, authenticated_client):
        resp = authenticated_client.get(reverse('dashboard'))
        assert resp.status_code == 200
        assert reverse('auditoria:lista').encode() not in resp.content

    def test_export_csv_requiere_admin(self, authenticated_client):
        resp = authenticated_client.get(reverse('auditoria:lista'), {'export': 'csv'})
        assert resp.status_code == 302

    def test_listado_y_filtros(self, admin_client, user_admin):
        AuditLog.objects.all().delete()
        usuario = get_user_model().objects.create_user(
            username='operador_filtro', password='testpass123', rol='BOLETERO'
        )
        registrar_auditoria(
            usuario=user_admin,
            accion=AuditLog.ACCION_CREAR,
            entidad='Agencia',
            entidad_id='12',
            descripcion='Agencia Cusco creada',
            datos={'ciudad': 'Cusco'},
        )
        registrar_auditoria(
            usuario=usuario,
            accion=AuditLog.ACCION_VENTA_PASAJE,
            entidad='Pasaje',
            entidad_id='99',
            descripcion='Pasaje vendido a Juan Pérez',
        )
        url = reverse('auditoria:lista')

        resp = admin_client.get(url)
        assert resp.status_code == 200
        assert 'Agencia Cusco creada' in resp.content.decode()
        assert 'Pasaje vendido a Juan Pérez' in resp.content.decode()

        resp = admin_client.get(url, {'q': 'Juan'})
        contenido = resp.content.decode()
        assert 'Pasaje vendido a Juan Pérez' in contenido
        assert 'Agencia Cusco creada' not in contenido

        resp = admin_client.get(url, {'usuario': 'operador_filtro'})
        contenido = resp.content.decode()
        assert 'Pasaje vendido a Juan Pérez' in contenido
        assert 'Agencia Cusco creada' not in contenido

        resp = admin_client.get(url, {'accion': AuditLog.ACCION_CREAR})
        contenido = resp.content.decode()
        assert 'Agencia Cusco creada' in contenido
        assert 'Pasaje vendido a Juan Pérez' not in contenido

        resp = admin_client.get(url, {'entidad': 'Pasaje'})
        contenido = resp.content.decode()
        assert 'Pasaje vendido a Juan Pérez' in contenido
        assert 'Agencia Cusco creada' not in contenido

        hoy = timezone.localdate()
        resp = admin_client.get(url, {'desde': hoy.isoformat(), 'hasta': hoy.isoformat()})
        contenido = resp.content.decode()
        assert 'Agencia Cusco creada' in contenido
        assert 'Pasaje vendido a Juan Pérez' in contenido

        manana = (hoy + timedelta(days=1)).isoformat()
        resp = admin_client.get(url, {'desde': manana})
        contenido = resp.content.decode()
        assert 'Agencia Cusco creada' not in contenido
        assert 'No hay registros de auditoría' in contenido

        resp = admin_client.get(url, {'hasta': (hoy - timedelta(days=1)).isoformat()})
        assert 'No hay registros de auditoría' in resp.content.decode()

        # Fechas inválidas se ignoran sin romper la vista
        resp = admin_client.get(url, {'desde': 'no-es-fecha', 'hasta': '31/12/2026'})
        assert resp.status_code == 200

    def test_paginacion_y_querystring(self, admin_client, user_admin):
        for i in range(35):
            registrar_auditoria(
                usuario=user_admin,
                accion=AuditLog.ACCION_CREAR,
                entidad='Agencia',
                descripcion=f'Registro {i}',
            )
        url = reverse('auditoria:lista')
        resp = admin_client.get(url, {'accion': AuditLog.ACCION_CREAR})
        assert resp.status_code == 200
        assert len(resp.context['page_obj']) == 30
        assert resp.context['total_registros'] == 35
        contenido = resp.content.decode()
        assert 'accion=CREAR' in contenido
        assert 'page=2' in contenido

        resp = admin_client.get(url, {'accion': AuditLog.ACCION_CREAR, 'page': 2})
        assert len(resp.context['page_obj']) == 5

        resp = admin_client.get(url, {'page': 'invalida'})
        assert resp.status_code == 200

    def test_export_csv(self, admin_client, user_admin):
        AuditLog.objects.all().delete()
        registrar_auditoria(
            usuario=user_admin,
            accion=AuditLog.ACCION_CREAR,
            entidad='Agencia',
            entidad_id='3',
            descripcion='=HIPERVINCULO("http://malo")',
            datos={'nota': '+suma'},
        )
        resp = admin_client.get(reverse('auditoria:lista'), {'export': 'csv'})
        assert resp.status_code == 200
        assert resp['Content-Type'].startswith('text/csv')
        assert 'attachment; filename="auditoria_' in resp['Content-Disposition']
        assert resp.content.startswith(b'\xef\xbb\xbf')

        texto = resp.content.decode('utf-8-sig')
        filas = list(csv.reader(io.StringIO(texto)))
        assert filas[0] == [
            'Fecha',
            'Usuario',
            'Acción',
            'Entidad',
            'ID entidad',
            'Descripción',
            'IP',
            'User-Agent',
            'Datos',
        ]
        assert len(filas) == 2
        assert filas[1][1] == 'admin_test'
        assert filas[1][2] == 'Crear'
        assert filas[1][3] == 'Agencia'
        assert filas[1][4] == '3'
        # Las celdas de texto que empiezan con prefijo de fórmula se neutralizan
        assert filas[1][5].startswith("'=HIPERVINCULO")
        assert '{"nota": "+suma"}' in filas[1][8]

    def test_export_csv_respeta_filtros(self, admin_client, user_admin):
        AuditLog.objects.all().delete()
        registrar_auditoria(usuario=user_admin, accion=AuditLog.ACCION_CREAR, descripcion='Visible')
        registrar_auditoria(usuario=user_admin, accion=AuditLog.ACCION_EDITAR, descripcion='Oculto')
        resp = admin_client.get(
            reverse('auditoria:lista'),
            {'export': 'csv', 'accion': AuditLog.ACCION_CREAR},
        )
        texto = resp.content.decode('utf-8-sig')
        assert 'Visible' in texto
        assert 'Oculto' not in texto


# =============================================================================
# Flujos auditados: usuarios
# =============================================================================


class TestAuditoriaUsuarios:
    def test_crear_usuario(self, admin_client, agencia_juliaca):
        resp = admin_client.post(
            reverse('usuarios:crear_usuario'),
            {
                'username': 'auditado',
                'first_name': 'A',
                'last_name': 'B',
                'email': 'a@test.com',
                'dni': '45678901',
                'rol': 'BOLETERO',
                'agencia': agencia_juliaca.id,
                'is_active': 'on',
                'password1': 'ClaveSegura123',
                'password2': 'ClaveSegura123',
            },
        )
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_CREAR).get()
        assert log.entidad == 'Usuario'
        assert log.datos['rol'] == 'BOLETERO'
        assert 'auditado' in log.descripcion

    def test_editar_usuario_registra_cambios(self, admin_client, user_boletero, agencia_juliaca):
        resp = admin_client.post(
            reverse('usuarios:editar_usuario', args=[user_boletero.id]),
            {
                'username': 'boletero_test',
                'first_name': 'Cambiado',
                'last_name': 'Test',
                'email': 'boletero@test.com',
                'dni': '12345678',
                'rol': 'JEFE',
                'agencia': agencia_juliaca.id,
                'is_active': 'on',
            },
        )
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_EDITAR).get()
        assert log.entidad == 'Usuario'
        assert log.entidad_id == str(user_boletero.id)
        assert 'rol' in log.datos['cambios']
        assert 'first_name' in log.datos['cambios']
        assert 'rol' in log.descripcion

    def test_editar_usuario_sin_cambios_no_audita(self, admin_client, user_boletero, agencia_juliaca):
        resp = admin_client.post(
            reverse('usuarios:editar_usuario', args=[user_boletero.id]),
            {
                'username': 'boletero_test',
                'first_name': 'Boletero',
                'last_name': 'Test',
                'email': 'boletero@test.com',
                'dni': '',
                'rol': 'BOLETERO',
                'agencia': agencia_juliaca.id,
                'is_active': 'on',
            },
        )
        assert resp.status_code == 302
        assert not _logs(AuditLog.ACCION_EDITAR).exists()

    def test_toggle_usuario_activa_y_desactiva(self, admin_client, user_boletero):
        url = reverse('usuarios:toggle_usuario', args=[user_boletero.id])
        admin_client.post(url)
        log = _logs(AuditLog.ACCION_DESACTIVAR).get()
        assert log.entidad == 'Usuario'
        assert log.datos == {'activo': False}

        admin_client.post(url)
        log = _logs(AuditLog.ACCION_ACTIVAR).get()
        assert log.datos == {'activo': True}

    def test_eliminar_usuario(self, admin_client, user_boletero):
        resp = admin_client.post(reverse('usuarios:eliminar_usuario', args=[user_boletero.id]))
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_ELIMINAR).get()
        assert log.entidad == 'Usuario'
        assert 'boletero_test' in log.descripcion

    def test_eliminar_usuario_con_dependencias_desactiva(self, admin_client, pasaje_vendido):
        vendedor = pasaje_vendido.vendedor
        resp = admin_client.post(reverse('usuarios:eliminar_usuario', args=[vendedor.id]))
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_DESACTIVAR).get()
        assert log.entidad == 'Usuario'
        assert log.datos['motivo'] == 'dependencias'
        assert 'tiene 1 pasajes' in log.descripcion

    def test_perfil_y_password(self, authenticated_client, user_boletero):
        resp = authenticated_client.post(
            reverse('usuarios:perfil'),
            {
                'first_name': 'PerfilNuevo',
                'last_name': 'Test',
                'email': 'boletero@test.com',
                'dni': '',
            },
        )
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_EDITAR).get()
        assert log.datos['propio'] is True
        assert 'first_name' in log.datos['cambios']

        resp = authenticated_client.post(
            reverse('usuarios:cambiar_password'),
            {
                'old_password': 'testpass123',
                'new_password1': 'NuevaClave456',
                'new_password2': 'NuevaClave456',
            },
        )
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_CAMBIO_PASSWORD).get()
        assert log.entidad == 'Usuario'
        assert log.entidad_id == str(user_boletero.id)


# =============================================================================
# Flujos auditados: flota
# =============================================================================


class TestAuditoriaFlota:
    def test_agencia_crud_y_toggle(self, admin_client, agencia_juliaca):
        resp = admin_client.post(
            reverse('flota:crear_agencia'),
            {
                'nombre': 'Agencia Auditada',
                'ciudad': 'Puno',
                'direccion': 'Jr. Prueba 1',
                'telefono': '051-111111',
                'activo': 'on',
            },
        )
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_CREAR).get()
        assert log.entidad == 'Agencia'
        assert log.datos['ciudad'] == 'Puno'

        resp = admin_client.post(
            reverse('flota:editar_agencia', args=[agencia_juliaca.id]),
            {
                'nombre': 'Terminal Central Juliaca',
                'ciudad': 'Juliaca',
                'direccion': 'Av. Nueva 999',
                'telefono': '051-321001',
                'activo': 'on',
            },
        )
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_EDITAR).get()
        assert 'direccion' in log.datos['cambios']
        assert log.datos['cambios']['direccion'] == {
            'antes': 'Av. Circunvalación 450',
            'despues': 'Av. Nueva 999',
        }

        admin_client.post(reverse('flota:toggle_agencia', args=[agencia_juliaca.id]))
        log = _logs(AuditLog.ACCION_DESACTIVAR).get()
        assert log.entidad == 'Agencia'

        resp = admin_client.post(reverse('flota:eliminar_agencia', args=[agencia_juliaca.id]))
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_ELIMINAR).get()
        assert 'Terminal Central Juliaca' in log.descripcion

    def test_ruta_cambio_de_precio(self, admin_client, ruta_jul_cusco, agencia_juliaca, agencia_cusco):
        resp = admin_client.post(
            reverse('flota:editar_ruta', args=[ruta_jul_cusco.id]),
            {
                'origen': agencia_juliaca.id,
                'destino': agencia_cusco.id,
                'precio_pasaje': '55.00',
                'tarifa_base_encomienda': '8.00',
                'tarifa_kg_encomienda': '3.00',
                'duracion_horas': '6.0',
                'activo': 'on',
            },
        )
        assert resp.status_code == 302
        editar = _logs(AuditLog.ACCION_EDITAR).get()
        assert editar.entidad == 'Ruta'
        assert editar.datos['cambios']['precio_pasaje'] == {'antes': '45.00', 'despues': '55.00'}
        precio = _logs(AuditLog.ACCION_CAMBIO_PRECIO).get()
        assert precio.entidad == 'Ruta'
        assert list(precio.datos['cambios'].keys()) == ['precio_pasaje']

    def test_ruta_crear_toggle_eliminar(self, admin_client, agencia_juliaca, agencia_cusco, ruta_jul_cusco):
        resp = admin_client.post(
            reverse('flota:crear_ruta'),
            {
                'origen': agencia_cusco.id,
                'destino': agencia_juliaca.id,
                'precio_pasaje': '45.00',
                'tarifa_base_encomienda': '8.00',
                'tarifa_kg_encomienda': '3.00',
                'duracion_horas': '6.0',
                'activo': 'on',
            },
        )
        assert resp.status_code == 302
        assert _logs(AuditLog.ACCION_CREAR).filter(entidad='Ruta').exists()

        admin_client.post(reverse('flota:toggle_ruta', args=[ruta_jul_cusco.id]))
        assert _logs(AuditLog.ACCION_DESACTIVAR).filter(entidad='Ruta').exists()

        resp = admin_client.post(reverse('flota:eliminar_ruta', args=[ruta_jul_cusco.id]))
        assert resp.status_code == 302
        assert _logs(AuditLog.ACCION_ELIMINAR).filter(entidad='Ruta').exists()

    def test_bus_y_conductor(self, admin_client, bus, conductor):
        resp = admin_client.post(
            reverse('flota:crear_bus'),
            {'placa': 'AUD-001', 'modelo': 'Modelo X', 'filas': 2, 'columnas': 2, 'activo': 'on'},
        )
        assert resp.status_code == 302
        bus_nuevo = bus.__class__.objects.get(placa='AUD-001')
        log = _logs(AuditLog.ACCION_CREAR).get()
        assert log.entidad == 'Bus'
        assert log.datos['total_asientos'] == 4

        resp = admin_client.post(
            reverse('flota:editar_bus', args=[bus_nuevo.id]),
            {'placa': 'AUD-001', 'modelo': 'Modelo Y', 'filas': 2, 'columnas': 2, 'activo': 'on'},
        )
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_EDITAR).filter(entidad='Bus').get()
        assert 'modelo' in log.datos['cambios']

        admin_client.post(reverse('flota:toggle_bus', args=[bus_nuevo.id]))
        assert _logs(AuditLog.ACCION_DESACTIVAR).filter(entidad='Bus').exists()

        resp = admin_client.post(reverse('flota:eliminar_bus', args=[bus_nuevo.id]))
        assert resp.status_code == 302
        assert _logs(AuditLog.ACCION_ELIMINAR).filter(entidad='Bus').exists()

        resp = admin_client.post(
            reverse('flota:crear_conductor'),
            {
                'dni': '45123456',
                'nombres': 'Conductor Nuevo',
                'licencia': 'Q45123456',
                'telefono': '951000000',
                'activo': 'on',
            },
        )
        assert resp.status_code == 302
        conductor_nuevo = conductor.__class__.objects.get(dni='45123456')
        assert _logs(AuditLog.ACCION_CREAR).filter(entidad='Conductor').exists()

        resp = admin_client.post(
            reverse('flota:editar_conductor', args=[conductor_nuevo.id]),
            {
                'dni': '45123456',
                'nombres': 'Conductor Editado',
                'licencia': 'Q45123456',
                'telefono': '951000000',
                'activo': 'on',
            },
        )
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_EDITAR).filter(entidad='Conductor').get()
        assert 'nombres' in log.datos['cambios']

        admin_client.post(reverse('flota:toggle_conductor', args=[conductor_nuevo.id]))
        assert _logs(AuditLog.ACCION_DESACTIVAR).filter(entidad='Conductor').exists()

        resp = admin_client.post(reverse('flota:eliminar_conductor', args=[conductor_nuevo.id]))
        assert resp.status_code == 302
        assert _logs(AuditLog.ACCION_ELIMINAR).filter(entidad='Conductor').exists()

    def test_salidas_crear_editar_cancelar_y_cambiar_estado(self, admin_client, ruta_jul_cusco, bus, conductor):
        fecha = (timezone.now() + timedelta(days=2)).strftime('%Y-%m-%dT%H:%M')
        resp = admin_client.post(
            reverse('flota:crear_salida'),
            {
                'ruta': ruta_jul_cusco.id,
                'bus': bus.id,
                'conductor': conductor.id,
                'fecha_hora_salida': fecha,
                'estado': 'PROGRAMADA',
                'activo': 'on',
            },
        )
        assert resp.status_code == 302
        salida = Salida.objects.order_by('-id').first()
        log = _logs(AuditLog.ACCION_CREAR).filter(entidad='Salida').get()
        assert log.entidad_id == str(salida.pk)

        fecha2 = (timezone.now() + timedelta(days=3)).strftime('%Y-%m-%dT%H:%M')
        resp = admin_client.post(
            reverse('flota:editar_salida', args=[salida.id]),
            {
                'ruta': ruta_jul_cusco.id,
                'bus': bus.id,
                'conductor': conductor.id,
                'fecha_hora_salida': fecha2,
                'estado': 'PROGRAMADA',
                'activo': 'on',
            },
        )
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_EDITAR).filter(entidad='Salida').get()
        assert 'fecha_hora_salida' in log.datos['cambios']

        resp = admin_client.post(
            reverse('flota:cambiar_estado_salida', args=[salida.id]),
            {'estado': 'EN_CURSO'},
        )
        assert resp.status_code == 200
        log = _logs(AuditLog.ACCION_CAMBIAR_ESTADO_SALIDA).get()
        assert log.datos['estado_nuevo'] == 'EN_CURSO'
        assert log.datos['estado_anterior'] == 'Programada'

        resp = admin_client.post(reverse('flota:cancelar_salida', args=[salida.id]))
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_CANCELAR_SALIDA).get()
        assert log.datos['estado_anterior'] == 'En curso'
        assert log.datos['estado_nuevo'] == 'CANCELADA'
        assert log.datos['pasajes_anulados'] == 0

    def test_cancelar_salida_informa_pasajes_anulados(self, admin_client, pasaje_vendido):
        salida = pasaje_vendido.salida
        resp = admin_client.post(reverse('flota:cancelar_salida', args=[salida.id]))
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_CANCELAR_SALIDA).get()
        assert log.datos['pasajes_anulados'] == 1


# =============================================================================
# Flujos auditados: pasajes
# =============================================================================


class TestAuditoriaPasajes:
    def test_venta_y_reserva(self, authenticated_client, salida):
        asientos = list(salida.bus.asientos.order_by('numero')[:2])

        resp = authenticated_client.post(
            reverse('pasajes:croquis_salida', args=[salida.id]),
            {
                'asiento_id': asientos[0].id,
                'pasajero_dni': '70001111',
                'pasajero_nombre': 'Ana Flores',
                'pasajero_telefono': '980111111',
                'accion': 'VENDIDO',
            },
        )
        assert resp.status_code == 302
        pasaje = Pasaje.objects.get(asiento=asientos[0])
        log = _logs(AuditLog.ACCION_VENTA_PASAJE).get()
        assert log.entidad == 'Pasaje'
        assert log.entidad_id == str(pasaje.pk)
        assert log.datos['asiento_numero'] == asientos[0].numero
        assert log.datos['precio'] == '45.00'
        assert log.datos['estado'] == 'VENDIDO'

        resp = authenticated_client.post(
            reverse('pasajes:croquis_salida', args=[salida.id]),
            {
                'asiento_id': asientos[1].id,
                'pasajero_dni': '70002222',
                'pasajero_nombre': 'Luis Ramos',
                'accion': 'RESERVADO',
            },
        )
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_RESERVA_PASAJE).get()
        assert log.datos['estado'] == 'RESERVADO'
        assert log.datos['pasajero_nombre'] == 'Luis Ramos'

    def test_venta_asiento_ocupado_no_audita(self, authenticated_client, pasaje_vendido):
        resp = authenticated_client.post(
            reverse('pasajes:croquis_salida', args=[pasaje_vendido.salida_id]),
            {
                'asiento_id': pasaje_vendido.asiento_id,
                'pasajero_dni': '70009999',
                'pasajero_nombre': 'Otro',
                'accion': 'VENDIDO',
            },
        )
        assert resp.status_code == 302
        assert not _logs(AuditLog.ACCION_VENTA_PASAJE).exists()

    def test_datos_incompletos_no_audita(self, authenticated_client, salida):
        resp = authenticated_client.post(reverse('pasajes:croquis_salida', args=[salida.id]), {})
        assert resp.status_code == 302
        assert not _logs(AuditLog.ACCION_VENTA_PASAJE).exists()

    def test_confirmar_reserva(self, authenticated_client, salida, user_boletero):
        asiento = salida.bus.asientos.first()
        pasaje = Pasaje.objects.create(
            salida=salida,
            asiento=asiento,
            pasajero_dni='70003333',
            pasajero_nombre='Sofía Apaza',
            precio=salida.ruta.precio_pasaje,
            estado='RESERVADO',
            vendedor=user_boletero,
        )
        resp = authenticated_client.post(reverse('pasajes:confirmar_reserva', args=[pasaje.id]))
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_CONFIRMAR_RESERVA).get()
        assert log.entidad_id == str(pasaje.pk)
        assert log.datos['pasajero_dni'] == '70003333'
        assert log.datos['asiento_numero'] == asiento.numero

    def test_anular_pasaje(self, authenticated_client, pasaje_vendido):
        resp = authenticated_client.post(reverse('pasajes:anular_pasaje', args=[pasaje_vendido.id]))
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_ANULAR_PASAJE).get()
        assert log.entidad_id == str(pasaje_vendido.pk)
        assert log.datos['estado_nuevo'] == 'ANULADO'
        assert log.datos['pasajero_nombre'] == 'Ana Flores'

    def test_postergar_pasaje(self, authenticated_client, pasaje_vendido, salida, bus, conductor):
        salida2 = Salida.objects.create(
            ruta=salida.ruta,
            bus=bus,
            conductor=conductor,
            fecha_hora_salida=timezone.now() + timedelta(hours=12),
            estado='PROGRAMADA',
        )
        resp = authenticated_client.post(
            reverse('pasajes:postergar_pasaje', args=[pasaje_vendido.id]),
            {'nueva_salida_id': salida2.id},
        )
        assert resp.status_code == 302
        nuevo = Pasaje.objects.get(salida=salida2, estado='VENDIDO')
        log = _logs(AuditLog.ACCION_POSTERGAR_PASAJE).get()
        assert log.entidad_id == str(pasaje_vendido.pk)
        assert log.datos['pasaje_anterior_id'] == pasaje_vendido.pk
        assert log.datos['pasaje_nuevo_id'] == nuevo.pk
        assert log.datos['salida_nueva_id'] == salida2.pk
        assert log.datos['asiento_nuevo_numero'] == nuevo.asiento.numero


# =============================================================================
# Flujos auditados: encomiendas y finanzas
# =============================================================================


class TestAuditoriaEncomiendas:
    def test_registrar_avanzar_y_baja(self, client, user_encomiendas, encomienda_recibida):
        client.force_login(user_encomiendas)
        ruta = encomienda_recibida.ruta
        salida = encomienda_recibida.salida

        resp = client.post(
            reverse('encomiendas:registrar'),
            {
                'ruta_id': ruta.id,
                'salida_id': salida.id,
                'remitente_dni': '71111112',
                'remitente_nombre': 'Remitente Auditado',
                'destinatario_dni': '72222223',
                'destinatario_nombre': 'Destinatario Auditado',
                'destinatario_telefono': '980000001',
                'descripcion': 'Caja auditada',
                'peso_kg': '3.00',
            },
        )
        assert resp.status_code == 302
        enc = encomienda_recibida.__class__.objects.get(remitente_dni='71111112')
        log = _logs(AuditLog.ACCION_REGISTRAR_ENCOMIENDA).get()
        assert log.entidad == 'Encomienda'
        assert log.entidad_id == str(enc.pk)
        assert log.datos['codigo_guia'] == enc.codigo_guia
        assert Decimal(log.datos['monto']) == Decimal('17.00')

        resp = client.post(reverse('encomiendas:avanzar', args=[enc.id]))
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_AVANZAR_ENCOMIENDA).get()
        assert log.datos['estado_anterior'] == 'Recibida'
        assert log.datos['estado_nuevo'] == 'EN_TRANSITO'

        # Empujar hasta ENTREGADA: al llegar al final ya no registra más cambios
        client.post(reverse('encomiendas:avanzar', args=[enc.id]))
        client.post(reverse('encomiendas:avanzar', args=[enc.id]))
        client.post(reverse('encomiendas:avanzar', args=[enc.id]))
        assert _logs(AuditLog.ACCION_AVANZAR_ENCOMIENDA).count() == 3

        resp = client.post(reverse('encomiendas:baja', args=[enc.id]))
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_BAJA_ENCOMIENDA).get()
        assert log.entidad_id == str(enc.pk)
        assert log.datos['activo'] is False
        assert log.datos['estado'] == 'ENTREGADA'


class TestAuditoriaFinanzas:
    def test_cierre_caja_crear_y_actualizar(self, authenticated_client, pasaje_vendido, user_boletero):
        url = reverse('finanzas:cierre_caja')
        resp = authenticated_client.post(url, {'observaciones': 'Primer cierre'})
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_CIERRE_CAJA).get()
        assert log.entidad == 'Cierre de caja'
        assert log.datos['creado'] is True
        assert Decimal(log.datos['total_pasajes']) == Decimal('45.00')
        assert Decimal(log.datos['monto_neto']) == Decimal('45.00')
        assert log.datos['observaciones'] == 'Primer cierre'

        resp = authenticated_client.post(url, {'observaciones': 'Segundo cierre'})
        assert resp.status_code == 302
        logs = list(_logs(AuditLog.ACCION_CIERRE_CAJA))
        assert len(logs) == 2
        assert logs[0].datos['creado'] is False
        assert logs[0].datos['observaciones'] == 'Segundo cierre'
        assert logs[0].entidad_id == logs[1].entidad_id

    def test_exportar_reporte_excel(self, admin_client, pasaje_vendido):
        hoy = timezone.localdate().strftime('%Y-%m-%d')
        resp = admin_client.get(
            reverse('finanzas:reportes'),
            {'fecha_inicio': hoy, 'fecha_fin': hoy, 'export': 'excel'},
        )
        assert resp.status_code == 200
        log = _logs(AuditLog.ACCION_EXPORTAR_REPORTE).get()
        assert log.entidad == 'Reporte'
        assert log.datos['formato'] == 'excel'
        assert log.datos['pasajes'] == 1
        assert Decimal(log.datos['total_pasajes']) == Decimal('45.00')

    def test_exportar_reporte_pdf(self, admin_client, pasaje_vendido):
        hoy = timezone.localdate().strftime('%Y-%m-%d')
        resp = admin_client.get(
            reverse('finanzas:reportes'),
            {'fecha_inicio': hoy, 'fecha_fin': hoy, 'export': 'pdf'},
        )
        assert resp.status_code == 200
        log = _logs(AuditLog.ACCION_EXPORTAR_REPORTE).get()
        assert log.datos['formato'] == 'pdf'

    def test_reporte_sin_exportar_no_audita(self, admin_client, pasaje_vendido):
        hoy = timezone.localdate().strftime('%Y-%m-%d')
        resp = admin_client.get(
            reverse('finanzas:reportes'),
            {'fecha_inicio': hoy, 'fecha_fin': hoy},
        )
        assert resp.status_code == 200
        assert not _logs(AuditLog.ACCION_EXPORTAR_REPORTE).exists()


# =============================================================================
# Django Admin
# =============================================================================


class TestAuditoriaDjangoAdmin:
    def test_crear_ruta_en_admin(self, admin_client, agencia_juliaca, agencia_cusco):
        resp = admin_client.post(
            reverse('admin:flota_ruta_add'),
            {
                'origen': agencia_juliaca.id,
                'destino': agencia_cusco.id,
                'precio_pasaje': '50.00',
                'tarifa_base_encomienda': '8.00',
                'tarifa_kg_encomienda': '3.00',
                'duracion_horas': '6.0',
                'activo': 'on',
            },
        )
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_CREAR).filter(entidad='Ruta').get()
        assert log.datos['admin'] is True
        assert log.datos['objeto'] == str(Ruta.objects.latest('id'))

    def test_editar_ruta_en_admin_genera_cambio_precio(
        self, admin_client, ruta_jul_cusco, agencia_juliaca, agencia_cusco
    ):
        resp = admin_client.post(
            reverse('admin:flota_ruta_change', args=[ruta_jul_cusco.id]),
            {
                'origen': agencia_juliaca.id,
                'destino': agencia_cusco.id,
                'precio_pasaje': '60.00',
                'tarifa_base_encomienda': '8.00',
                'tarifa_kg_encomienda': '3.00',
                'duracion_horas': '6.0',
                'activo': 'on',
            },
        )
        assert resp.status_code == 302
        editar = _logs(AuditLog.ACCION_EDITAR).filter(entidad='Ruta').get()
        assert editar.datos['cambios']['precio_pasaje'] == {'antes': '45.00', 'despues': '60.00'}
        precio = _logs(AuditLog.ACCION_CAMBIO_PRECIO).get()
        assert precio.datos['cambios'] == {'precio_pasaje': {'antes': '45.00', 'despues': '60.00'}}

    def test_eliminar_ruta_en_admin(self, admin_client, ruta_jul_cusco):
        resp = admin_client.post(
            reverse('admin:flota_ruta_delete', args=[ruta_jul_cusco.id]),
            {'post': 'yes'},
        )
        assert resp.status_code == 302
        log = _logs(AuditLog.ACCION_ELIMINAR).filter(entidad='Ruta').get()
        assert log.datos['admin'] is True

    def test_admin_auditoria_es_solo_lectura(self, admin_client, user_admin):
        log = registrar_auditoria(usuario=user_admin, accion=AuditLog.ACCION_CREAR, descripcion='Solo lectura')
        changelist = reverse('admin:auditoria_auditlog_changelist')
        resp = admin_client.get(changelist)
        assert resp.status_code == 200
        assert 'Solo lectura' in resp.content.decode()

        # No hay botón ni vista para añadir
        assert admin_client.get(reverse('admin:auditoria_auditlog_add')).status_code == 403

        change = reverse('admin:auditoria_auditlog_change', args=[log.id])
        resp = admin_client.get(change)
        assert resp.status_code == 200
        resp = admin_client.post(change, {'descripcion': 'hackeado'})
        assert resp.status_code == 403
        log.refresh_from_db()
        assert log.descripcion == 'Solo lectura'

        delete = reverse('admin:auditoria_auditlog_delete', args=[log.id])
        resp = admin_client.post(delete, {'post': 'yes'})
        assert resp.status_code == 403
        assert AuditLog.objects.filter(id=log.id).exists()
