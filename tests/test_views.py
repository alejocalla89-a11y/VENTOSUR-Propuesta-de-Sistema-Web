"""
Tests de integración de vistas y flujos principales de VentoSur.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from encomiendas.models import Encomienda
from finanzas.models import CierreCaja
from flota.models import Agencia, Bus, Conductor, Ruta, Salida
from pasajes.models import Pasaje

pytestmark = pytest.mark.django_db


# =============================================================================
# Autenticación y permisos
# =============================================================================


class TestAuthPermisos:
    def test_dashboard_requiere_login(self, client):
        resp = client.get(reverse('dashboard'))
        assert resp.status_code == 302
        assert '/login/' in resp.url

    def test_login_exitoso_redirige_dashboard(self, client, user_boletero):
        resp = client.post(
            reverse('login'),
            {
                'username': 'boletero_test',
                'password': 'testpass123',
            },
        )
        assert resp.status_code == 302
        assert resp.url == reverse('dashboard')

    def test_boletero_no_puede_ver_agencias(self, authenticated_client):
        resp = authenticated_client.get(reverse('flota:lista_agencias'))
        assert resp.status_code == 302
        assert resp.url == reverse('dashboard')

    def test_boletero_no_puede_ver_reportes(self, authenticated_client):
        resp = authenticated_client.get(reverse('finanzas:reportes'))
        assert resp.status_code == 302
        assert resp.url == reverse('dashboard')

    def test_anonimo_redirige_a_login_en_vista_protegida(self, client):
        resp = client.get(reverse('flota:lista_buses'))
        assert resp.status_code == 302
        assert reverse('login') in resp.url

    def test_seguimiento_publico_sin_login(self, client):
        resp = client.get(reverse('seguimiento_publico'))
        assert resp.status_code == 200

    def test_health_check(self, client):
        resp = client.get('/health/')
        assert resp.status_code == 200
        data = resp.json()
        assert data['status'] in ('healthy', 'degraded')

    def test_liveness_check(self, client):
        resp = client.get('/health/live/')
        assert resp.status_code == 200
        assert resp.json()['status'] == 'alive'


# =============================================================================
# Flota - CRUD
# =============================================================================


class TestFlotaViews:
    def test_dashboard_flota(self, admin_client):
        resp = admin_client.get(reverse('flota:dashboard'))
        assert resp.status_code == 200
        assert 'flota/dashboard.html' in [t.name for t in resp.templates]

    def test_lista_agencias(self, admin_client, agencia_juliaca):
        resp = admin_client.get(reverse('flota:lista_agencias'))
        assert resp.status_code == 200
        assert b'Terminal Central Juliaca' in resp.content

    def test_crear_agencia(self, admin_client):
        resp = admin_client.post(
            reverse('flota:crear_agencia'),
            {
                'nombre': 'Nueva Agencia',
                'ciudad': 'Puno',
                'direccion': 'Av. Test 123',
                'telefono': '051-000000',
                'activo': 'on',
            },
        )
        assert resp.status_code == 302
        assert Agencia.objects.filter(nombre='Nueva Agencia').exists()

    def test_toggle_agencia(self, admin_client, agencia_juliaca):
        assert agencia_juliaca.activo is True
        resp = admin_client.post(reverse('flota:toggle_agencia', args=[agencia_juliaca.id]))
        assert resp.status_code == 200
        assert resp.json()['activo'] is False
        agencia_juliaca.refresh_from_db()
        assert agencia_juliaca.activo is False

    def test_crear_ruta(self, admin_client, agencia_juliaca, agencia_cusco):
        resp = admin_client.post(
            reverse('flota:crear_ruta'),
            {
                'origen': agencia_juliaca.id,
                'destino': agencia_cusco.id,
                'precio_pasaje': '45.00',
                'tarifa_base_encomienda': '8.00',
                'tarifa_kg_encomienda': '3.00',
                'duracion_horas': '6.0',
                'activo': 'on',
            },
        )
        assert resp.status_code == 302
        assert Ruta.objects.filter(origen=agencia_juliaca, destino=agencia_cusco).exists()

    def test_crear_ruta_mismo_origen_destino_invalido(self, admin_client, agencia_juliaca):
        resp = admin_client.post(
            reverse('flota:crear_ruta'),
            {
                'origen': agencia_juliaca.id,
                'destino': agencia_juliaca.id,
                'precio_pasaje': '10.00',
                'tarifa_base_encomienda': '5.00',
                'tarifa_kg_encomienda': '2.00',
                'duracion_horas': '1.0',
                'activo': 'on',
            },
        )
        assert resp.status_code == 200  # Re-renderiza formulario con errores
        assert not Ruta.objects.exists()

    def test_crear_bus_genera_asientos(self, admin_client):
        resp = admin_client.post(
            reverse('flota:crear_bus'),
            {
                'placa': 'NUE-001',
                'modelo': 'Test Model',
                'filas': 2,
                'columnas': 4,
                'activo': 'on',
            },
        )
        assert resp.status_code == 302
        bus = Bus.objects.get(placa='NUE-001')
        assert bus.asientos.count() == 8

    def test_crear_conductor(self, admin_client):
        resp = admin_client.post(
            reverse('flota:crear_conductor'),
            {
                'dni': '45123456',
                'nombres': 'Carlos Test',
                'licencia': 'Q45123456',
                'telefono': '951000000',
                'activo': 'on',
            },
        )
        assert resp.status_code == 302
        assert Conductor.objects.filter(dni='45123456').exists()

    def test_crear_salida(self, admin_client, ruta_jul_cusco, bus, conductor):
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
        assert Salida.objects.filter(ruta=ruta_jul_cusco, bus=bus).exists()

    def test_detalle_bus_croquis(self, admin_client, bus):
        resp = admin_client.get(reverse('flota:detalle_bus', args=[bus.id]))
        assert resp.status_code == 200
        assert b'Z1A-901' in resp.content

    def test_cancelar_salida_anula_pasajes(self, admin_client, pasaje_vendido):
        salida = pasaje_vendido.salida
        resp = admin_client.post(reverse('flota:cancelar_salida', args=[salida.id]))
        assert resp.status_code == 302
        salida.refresh_from_db()
        assert salida.estado == 'CANCELADA'
        pasaje_vendido.refresh_from_db()
        assert pasaje_vendido.estado == 'ANULADO'


# =============================================================================
# Usuarios
# =============================================================================


class TestUsuariosViews:
    def test_lista_usuarios_admin(self, admin_client, user_boletero):
        resp = admin_client.get(reverse('usuarios:lista_usuarios'))
        assert resp.status_code == 200
        assert b'boletero_test' in resp.content

    def test_boletero_no_gestiona_usuarios(self, authenticated_client):
        resp = authenticated_client.get(reverse('usuarios:lista_usuarios'))
        assert resp.status_code == 302
        assert resp.url == reverse('dashboard')

    def test_crear_usuario_admin(self, admin_client, agencia_juliaca):
        resp = admin_client.post(
            reverse('usuarios:crear_usuario'),
            {
                'username': 'nuevo_boletero',
                'first_name': 'Nuevo',
                'last_name': 'User',
                'email': 'nuevo@test.com',
                'dni': '45678901',
                'rol': 'BOLETERO',
                'agencia': agencia_juliaca.id,
                'is_active': 'on',
                'password1': 'ClaveSegura123',
                'password2': 'ClaveSegura123',
            },
        )
        assert resp.status_code == 302
        from django.contrib.auth import get_user_model

        User = get_user_model()
        user = User.objects.get(username='nuevo_boletero')
        assert user.check_password('ClaveSegura123')
        assert user.rol == 'BOLETERO'

    def test_crear_usuario_passwords_no_coinciden(self, admin_client):
        resp = admin_client.post(
            reverse('usuarios:crear_usuario'),
            {
                'username': 'mismatch',
                'first_name': 'A',
                'last_name': 'B',
                'rol': 'BOLETERO',
                'is_active': 'on',
                'password1': 'ClaveSegura123',
                'password2': 'OtraClave123',
            },
        )
        assert resp.status_code == 200
        from django.contrib.auth import get_user_model

        assert not get_user_model().objects.filter(username='mismatch').exists()

    def test_toggle_usuario(self, admin_client, user_boletero):
        resp = admin_client.post(reverse('usuarios:toggle_usuario', args=[user_boletero.id]))
        assert resp.status_code == 200
        assert resp.json()['activo'] is False
        user_boletero.refresh_from_db()
        assert user_boletero.is_active is False

    def test_no_puede_desactivarse_a_si_mismo(self, admin_client, user_admin):
        resp = admin_client.post(reverse('usuarios:toggle_usuario', args=[user_admin.id]))
        assert resp.status_code == 400

    def test_eliminar_usuario_sin_actividad(self, admin_client, user_boletero):
        resp = admin_client.post(reverse('usuarios:eliminar_usuario', args=[user_boletero.id]))
        assert resp.status_code == 302
        from django.contrib.auth import get_user_model

        assert not get_user_model().objects.filter(id=user_boletero.id).exists()

    def test_eliminar_usuario_con_actividad_desactiva(self, admin_client, pasaje_vendido):
        vendedor = pasaje_vendido.vendedor
        resp = admin_client.post(reverse('usuarios:eliminar_usuario', args=[vendedor.id]))
        assert resp.status_code == 302
        from django.contrib.auth import get_user_model

        vendedor_db = get_user_model().objects.get(id=vendedor.id)
        assert vendedor_db.is_active is False  # Desactivado, no borrado

    def test_perfil_requiere_login(self, client):
        resp = client.get(reverse('usuarios:perfil'))
        assert resp.status_code == 302

    def test_perfil_edicion(self, authenticated_client, user_boletero):
        resp = authenticated_client.post(
            reverse('usuarios:perfil'),
            {
                'first_name': 'Editado',
                'last_name': 'Apellido',
                'email': 'editado@test.com',
                'dni': '12345678',
            },
        )
        assert resp.status_code == 302
        user_boletero.refresh_from_db()
        assert user_boletero.first_name == 'Editado'

    def test_cambiar_password(self, authenticated_client, user_boletero):
        resp = authenticated_client.post(
            reverse('usuarios:cambiar_password'),
            {
                'old_password': 'testpass123',
                'new_password1': 'NuevaClave456',
                'new_password2': 'NuevaClave456',
            },
        )
        assert resp.status_code == 302
        user_boletero.refresh_from_db()
        assert user_boletero.check_password('NuevaClave456')


# =============================================================================
# Pasajes
# =============================================================================


class TestPasajesViews:
    def test_lista_salidas(self, authenticated_client, salida):
        resp = authenticated_client.get(reverse('pasajes:salidas'))
        assert resp.status_code == 200
        assert b'Juliaca' in resp.content

    def test_croquis_get(self, authenticated_client, salida):
        resp = authenticated_client.get(reverse('pasajes:croquis_salida', args=[salida.id]))
        assert resp.status_code == 200
        assert b'Croquis' in resp.content

    def test_vender_asiento(self, authenticated_client, salida, user_boletero):
        asiento = salida.bus.asientos.first()
        resp = authenticated_client.post(
            reverse('pasajes:croquis_salida', args=[salida.id]),
            {
                'asiento_id': asiento.id,
                'pasajero_dni': '70001111',
                'pasajero_nombre': 'Ana Flores',
                'pasajero_telefono': '980111111',
                'accion': 'VENDIDO',
            },
        )
        assert resp.status_code == 302
        pasaje = Pasaje.objects.get(salida=salida, asiento=asiento)
        assert pasaje.estado == 'VENDIDO'
        assert pasaje.vendedor == user_boletero

    def test_reservar_asiento_asigna_limite(self, authenticated_client, salida):
        asiento = salida.bus.asientos.first()
        resp = authenticated_client.post(
            reverse('pasajes:croquis_salida', args=[salida.id]),
            {
                'asiento_id': asiento.id,
                'pasajero_dni': '70002222',
                'pasajero_nombre': 'Luis Ramos',
                'accion': 'RESERVADO',
            },
        )
        assert resp.status_code == 302
        pasaje = Pasaje.objects.get(salida=salida, asiento=asiento)
        assert pasaje.estado == 'RESERVADO'
        assert pasaje.fecha_limite_reserva is not None

    def test_no_vender_asiento_ocupado(self, authenticated_client, salida, pasaje_vendido):
        resp = authenticated_client.post(
            reverse('pasajes:croquis_salida', args=[salida.id]),
            {
                'asiento_id': pasaje_vendido.asiento_id,
                'pasajero_dni': '70009999',
                'pasajero_nombre': 'Otro',
                'accion': 'VENDIDO',
            },
        )
        assert resp.status_code == 302
        assert Pasaje.objects.filter(salida=salida, asiento=pasaje_vendido.asiento).count() == 1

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
        pasaje.refresh_from_db()
        assert pasaje.estado == 'VENDIDO'
        assert pasaje.fecha_limite_reserva is None

    def test_anular_pasaje_permitido(self, authenticated_client, pasaje_vendido):
        resp = authenticated_client.post(reverse('pasajes:anular_pasaje', args=[pasaje_vendido.id]))
        assert resp.status_code == 302
        pasaje_vendido.refresh_from_db()
        assert pasaje_vendido.estado == 'ANULADO'

    def test_anular_pasaje_bloqueado_menos_2h(self, authenticated_client, salida, user_boletero):
        salida_cercana = Salida.objects.create(
            ruta=salida.ruta,
            bus=salida.bus,
            conductor=salida.conductor,
            fecha_hora_salida=timezone.now() + timedelta(hours=1),
            estado='PROGRAMADA',
        )
        pasaje = Pasaje.objects.create(
            salida=salida_cercana,
            asiento=salida_cercana.bus.asientos.first(),
            pasajero_dni='70004444',
            pasajero_nombre='Diego Chura',
            precio=salida.ruta.precio_pasaje,
            estado='VENDIDO',
            vendedor=user_boletero,
        )
        resp = authenticated_client.post(reverse('pasajes:anular_pasaje', args=[pasaje.id]))
        assert resp.status_code == 302
        pasaje.refresh_from_db()
        assert pasaje.estado == 'VENDIDO'  # No se anuló

    def test_reserva_vencida_se_libera(self, authenticated_client, salida, user_boletero):
        asiento = salida.bus.asientos.first()
        pasaje = Pasaje.objects.create(
            salida=salida,
            asiento=asiento,
            pasajero_dni='70005555',
            pasajero_nombre='Elena Cruz',
            precio=salida.ruta.precio_pasaje,
            estado='RESERVADO',
            vendedor=user_boletero,
        )
        # Forzar vencimiento
        Pasaje.objects.filter(id=pasaje.id).update(fecha_limite_reserva=timezone.now() - timedelta(minutes=5))
        authenticated_client.get(reverse('pasajes:salidas'))
        pasaje.refresh_from_db()
        assert pasaje.estado == 'ANULADO'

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
        pasaje_vendido.refresh_from_db()
        assert pasaje_vendido.estado == 'POSTERGADO'
        nuevo = Pasaje.objects.get(salida=salida2, estado='VENDIDO')
        assert nuevo.pasajero_dni == pasaje_vendido.pasajero_dni

    def test_manifiesto(self, authenticated_client, pasaje_vendido):
        salida = pasaje_vendido.salida
        resp = authenticated_client.get(reverse('pasajes:manifiesto', args=[salida.id]))
        assert resp.status_code == 200
        assert b'Ana Flores' in resp.content


# =============================================================================
# Encomiendas
# =============================================================================


class TestEncomiendasViews:
    def test_seguimiento_publico_encontrado(self, client, encomienda_recibida):
        resp = client.get(reverse('seguimiento_publico'), {'codigo': encomienda_recibida.codigo_guia})
        assert resp.status_code == 200
        assert encomienda_recibida.remitente_nombre.encode() in resp.content

    def test_seguimiento_publico_no_encontrado(self, client):
        resp = client.get(reverse('seguimiento_publico'), {'codigo': 'ENC-0000-0000'})
        assert resp.status_code == 200

    def test_lista_encomiendas(self, authenticated_client, encomienda_recibida):
        # boletero no tiene acceso a encomiendas
        resp = authenticated_client.get(reverse('encomiendas:lista'))
        assert resp.status_code == 302

    def test_lista_encomiendas_encargado(self, client, user_encomiendas, encomienda_recibida):
        client.force_login(user_encomiendas)
        resp = client.get(reverse('encomiendas:lista'))
        assert resp.status_code == 200
        assert encomienda_recibida.codigo_guia.encode() in resp.content

    def test_registrar_encomienda(self, client, user_encomiendas, ruta_jul_cusco, salida):
        client.force_login(user_encomiendas)
        resp = client.post(
            reverse('encomiendas:registrar'),
            {
                'ruta_id': ruta_jul_cusco.id,
                'salida_id': salida.id,
                'remitente_dni': '71111111',
                'remitente_nombre': 'Remitente Test',
                'destinatario_dni': '72222222',
                'destinatario_nombre': 'Destinatario Test',
                'destinatario_telefono': '980000000',
                'descripcion': 'Paquete de prueba',
                'peso_kg': '3.00',
            },
        )
        assert resp.status_code == 302
        enc = Encomienda.objects.get(remitente_dni='71111111')
        # 8.00 + 3.00 * 3.00 = 17.00
        assert enc.monto == Decimal('17.00')

    def test_registrar_encomienda_peso_invalido(self, client, user_encomiendas, ruta_jul_cusco):
        client.force_login(user_encomiendas)
        resp = client.post(
            reverse('encomiendas:registrar'),
            {
                'ruta_id': ruta_jul_cusco.id,
                'peso_kg': '0',
                'remitente_nombre': 'X',
            },
        )
        assert resp.status_code == 302  # Redirige con mensaje de error
        assert not Encomienda.objects.exists()

    def test_avanzar_estado(self, client, user_encomiendas, encomienda_recibida):
        client.force_login(user_encomiendas)
        resp = client.post(reverse('encomiendas:avanzar', args=[encomienda_recibida.id]))
        assert resp.status_code == 302
        encomienda_recibida.refresh_from_db()
        assert encomienda_recibida.estado == 'EN_TRANSITO'

    def test_baja_logica(self, client, user_encomiendas, encomienda_recibida):
        client.force_login(user_encomiendas)
        resp = client.post(reverse('encomiendas:baja', args=[encomienda_recibida.id]))
        assert resp.status_code == 302
        encomienda_recibida.refresh_from_db()
        assert encomienda_recibida.activo is False


# =============================================================================
# Finanzas
# =============================================================================


class TestFinanzasViews:
    def test_dashboard_autenticado(self, authenticated_client, pasaje_vendido):
        resp = authenticated_client.get(reverse('dashboard'))
        assert resp.status_code == 200
        assert b'Panel de Control' in resp.content

    def test_cierre_caja_get(self, authenticated_client):
        resp = authenticated_client.get(reverse('finanzas:cierre_caja'))
        assert resp.status_code == 200

    def test_cierre_caja_post(self, authenticated_client, pasaje_vendido, user_boletero):
        resp = authenticated_client.post(
            reverse('finanzas:cierre_caja'),
            {
                'observaciones': 'Sin novedades',
            },
        )
        assert resp.status_code == 302
        cierre = CierreCaja.objects.get(usuario=user_boletero, fecha=timezone.localdate())
        assert cierre.total_pasajes == Decimal('45.00')
        assert cierre.observaciones == 'Sin novedades'

    def test_reportes_por_fecha(self, admin_client, pasaje_vendido):
        hoy = timezone.localdate().strftime('%Y-%m-%d')
        resp = admin_client.get(
            reverse('finanzas:reportes'),
            {
                'fecha_inicio': hoy,
                'fecha_fin': hoy,
            },
        )
        assert resp.status_code == 200
        assert b'Ana Flores' in resp.content

    def test_reporte_export_excel(self, admin_client, pasaje_vendido):
        hoy = timezone.localdate().strftime('%Y-%m-%d')
        resp = admin_client.get(
            reverse('finanzas:reportes'),
            {
                'fecha_inicio': hoy,
                'fecha_fin': hoy,
                'export': 'excel',
            },
        )
        assert resp.status_code == 200
        assert 'spreadsheetml' in resp['Content-Type']

    def test_reporte_export_pdf(self, admin_client, pasaje_vendido):
        hoy = timezone.localdate().strftime('%Y-%m-%d')
        resp = admin_client.get(
            reverse('finanzas:reportes'),
            {
                'fecha_inicio': hoy,
                'fecha_fin': hoy,
                'export': 'pdf',
            },
        )
        assert resp.status_code == 200
        assert resp['Content-Type'] == 'application/pdf'
        assert resp.content.startswith(b'%PDF')
