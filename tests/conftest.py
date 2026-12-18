"""
Configuración global de pytest y fixtures para VentoSur.
pytest-django se encarga de configurar Django y la base de datos de tests.
"""

import os

# Debe definirse ANTES de que pytest-django cargue los settings.
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
os.environ['DJANGO_ENV'] = 'testing'

from datetime import timedelta  # noqa: E402
from decimal import Decimal  # noqa: E402

import pytest  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402

# =============================================================================
# Usuarios
# =============================================================================


@pytest.fixture
def user_admin(db):
    User = get_user_model()
    return User.objects.create_superuser(
        username='admin_test',
        email='admin@test.com',
        password='testpass123',
        rol='ADMIN',
        first_name='Admin',
        last_name='Test',
    )


@pytest.fixture
def agencia_juliaca(db):
    from flota.models import Agencia

    return Agencia.objects.create(
        nombre='Terminal Central Juliaca',
        ciudad='Juliaca',
        direccion='Av. Circunvalación 450',
        telefono='051-321001',
    )


@pytest.fixture
def agencia_cusco(db):
    from flota.models import Agencia

    return Agencia.objects.create(
        nombre='Terminal Cusco',
        ciudad='Cusco',
        direccion='Av. Velasco Astete 890',
        telefono='084-221003',
    )


@pytest.fixture
def user_jefe(db, agencia_juliaca):
    User = get_user_model()
    return User.objects.create_user(
        username='jefe_test',
        email='jefe@test.com',
        password='testpass123',
        rol='JEFE',
        agencia=agencia_juliaca,
        first_name='Jefe',
        last_name='Test',
    )


@pytest.fixture
def user_boletero(db, agencia_juliaca):
    User = get_user_model()
    return User.objects.create_user(
        username='boletero_test',
        email='boletero@test.com',
        password='testpass123',
        rol='BOLETERO',
        agencia=agencia_juliaca,
        first_name='Boletero',
        last_name='Test',
    )


@pytest.fixture
def user_encomiendas(db, agencia_juliaca):
    User = get_user_model()
    return User.objects.create_user(
        username='encomiendas_test',
        email='encomiendas@test.com',
        password='testpass123',
        rol='ENCOMIENDAS',
        agencia=agencia_juliaca,
        first_name='Encomiendas',
        last_name='Test',
    )


# =============================================================================
# Flota
# =============================================================================


@pytest.fixture
def ruta_jul_cusco(db, agencia_juliaca, agencia_cusco):
    from flota.models import Ruta

    return Ruta.objects.create(
        origen=agencia_juliaca,
        destino=agencia_cusco,
        precio_pasaje=Decimal('45.00'),
        tarifa_base_encomienda=Decimal('8.00'),
        tarifa_kg_encomienda=Decimal('3.00'),
        duracion_horas=Decimal('6.0'),
    )


@pytest.fixture
def bus(db):
    from flota.models import Bus

    return Bus.objects.create(
        placa='Z1A-901',
        modelo='Marcopolo G7',
        filas=10,
        columnas=4,
    )


@pytest.fixture
def conductor(db):
    from flota.models import Conductor

    return Conductor.objects.create(
        dni='40112233',
        nombres='Jorge Paredes',
        licencia='Q40112233',
        telefono='951111111',
    )


@pytest.fixture
def salida(db, ruta_jul_cusco, bus, conductor):
    from django.utils import timezone

    from flota.models import Salida

    return Salida.objects.create(
        ruta=ruta_jul_cusco,
        bus=bus,
        conductor=conductor,
        fecha_hora_salida=timezone.now() + timedelta(hours=6),
        estado='PROGRAMADA',
    )


# =============================================================================
# Pasajes / Encomiendas
# =============================================================================


@pytest.fixture
def pasaje_vendido(db, salida, user_boletero):
    from pasajes.models import Pasaje

    asiento = salida.bus.asientos.first()
    return Pasaje.objects.create(
        salida=salida,
        asiento=asiento,
        pasajero_dni='70001111',
        pasajero_nombre='Ana Flores',
        pasajero_telefono='980111111',
        precio=salida.ruta.precio_pasaje,
        estado='VENDIDO',
        vendedor=user_boletero,
    )


@pytest.fixture
def encomienda_recibida(db, ruta_jul_cusco, salida, user_encomiendas):
    from encomiendas.models import Encomienda

    return Encomienda.objects.create(
        ruta=ruta_jul_cusco,
        salida=salida,
        remitente_dni='71111111',
        remitente_nombre='Mateo Silva',
        destinatario_dni='72222222',
        destinatario_nombre='Valeria Soto',
        descripcion='Caja con repuestos',
        peso_kg=Decimal('4.50'),
        estado='RECIBIDA',
        encargado=user_encomiendas,
    )


# =============================================================================
# Clientes autenticados
# =============================================================================


@pytest.fixture
def authenticated_client(client, user_boletero):
    client.force_login(user_boletero)
    return client


@pytest.fixture
def admin_client(client, user_admin):
    client.force_login(user_admin)
    return client


# =============================================================================
# Helpers de assertion
# =============================================================================


def assert_response_ok(response, expected_status=200):
    assert (
        response.status_code == expected_status
    ), f'Expected {expected_status}, got {response.status_code}: {response.content}'


def assert_redirect(response, expected_url=None):
    assert response.status_code in (301, 302), f'Expected redirect, got {response.status_code}'
    if expected_url:
        assert expected_url in response.url, f'Expected redirect to {expected_url}, got {response.url}'


def assert_template_used(response, template_name):
    names = [t.name for t in response.templates if t.name]
    assert template_name in names, f'Template {template_name} not used. Templates: {names}'


def assert_contains(response, text, count=None):
    content = response.content.decode('utf-8')
    if count is not None:
        assert content.count(text) == count, f'Expected {count} occurrences of "{text}", found {content.count(text)}'
    else:
        assert text in content, f'Text "{text}" not found in response'
