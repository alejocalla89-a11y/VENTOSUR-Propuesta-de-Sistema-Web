"""
Tests para la app Flota.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from flota.models import Agencia, Asiento, Bus, Conductor, Ruta, Salida

pytestmark = pytest.mark.django_db


class TestAgencia:
    """Tests para el modelo Agencia."""

    def test_crear_agencia(self, agencia_juliaca):
        assert agencia_juliaca.nombre == 'Terminal Central Juliaca'
        assert agencia_juliaca.ciudad == 'Juliaca'
        assert agencia_juliaca.activo is True
        assert str(agencia_juliaca) == 'Terminal Central Juliaca (Juliaca)'

    def test_agencia_activo_default(self):
        agencia = Agencia.objects.create(
            nombre='Test Agencia',
            ciudad='Test City',
            direccion='Test Address',
        )
        assert agencia.activo is True


class TestRuta:
    """Tests para el modelo Ruta."""

    def test_crear_ruta(self, ruta_jul_cusco, agencia_juliaca, agencia_cusco):
        assert ruta_jul_cusco.origen == agencia_juliaca
        assert ruta_jul_cusco.destino == agencia_cusco
        assert ruta_jul_cusco.precio_pasaje == Decimal('45.00')
        assert ruta_jul_cusco.tarifa_base_encomienda == Decimal('8.00')
        assert ruta_jul_cusco.tarifa_kg_encomienda == Decimal('3.00')
        assert ruta_jul_cusco.duracion_horas == Decimal('6.0')
        assert str(ruta_jul_cusco) == 'Juliaca → Cusco'

    def test_ruta_origen_destino_unicos(self, agencia_juliaca, agencia_cusco):
        Ruta.objects.create(
            origen=agencia_juliaca,
            destino=agencia_cusco,
            precio_pasaje=Decimal('50.00'),
        )
        with pytest.raises(IntegrityError), transaction.atomic():
            Ruta.objects.create(
                origen=agencia_juliaca,
                destino=agencia_cusco,
                precio_pasaje=Decimal('60.00'),
            )

    def test_ruta_mismo_origen_destino_falla(self, agencia_juliaca):
        ruta = Ruta(
            origen=agencia_juliaca,
            destino=agencia_juliaca,
            precio_pasaje=Decimal('10.00'),
        )
        with pytest.raises(ValidationError):
            ruta.clean()


class TestBus:
    """Tests para el modelo Bus."""

    def test_crear_bus_genera_asientos(self, bus):
        assert bus.placa == 'Z1A-901'
        assert bus.modelo == 'Marcopolo G7'
        assert bus.filas == 10
        assert bus.columnas == 4
        assert bus.total_asientos == 40
        assert bus.asientos.count() == 40
        assert str(bus) == 'Z1A-901 - Marcopolo G7 (40 asientos)'

    def test_asientos_creados_correctamente(self, bus):
        asientos = list(bus.asientos.order_by('numero'))
        assert asientos[0].numero == 1
        assert asientos[0].fila == 1
        assert asientos[0].columna == 1
        assert asientos[-1].numero == 40
        assert asientos[-1].fila == 10
        assert asientos[-1].columna == 4

    def test_bus_placa_unica(self):
        Bus.objects.create(placa='ABC-123', modelo='Test', filas=5, columnas=4)
        with pytest.raises(IntegrityError), transaction.atomic():
            Bus.objects.create(placa='ABC-123', modelo='Test2', filas=5, columnas=4)


class TestConductor:
    """Tests para el modelo Conductor."""

    def test_crear_conductor(self, conductor):
        assert conductor.dni == '40112233'
        assert conductor.nombres == 'Jorge Paredes'
        assert conductor.licencia == 'Q40112233'
        assert conductor.activo is True
        assert str(conductor) == 'Jorge Paredes (Lic: Q40112233)'

    def test_conductor_dni_unico(self):
        Conductor.objects.create(dni='12345678', nombres='Test', licencia='L12345678')
        with pytest.raises(IntegrityError), transaction.atomic():
            Conductor.objects.create(dni='12345678', nombres='Test2', licencia='L87654321')

    def test_conductor_licencia_unica(self):
        Conductor.objects.create(dni='12345678', nombres='Test', licencia='LIC-UNICA')
        with pytest.raises(IntegrityError), transaction.atomic():
            Conductor.objects.create(dni='87654321', nombres='Test2', licencia='LIC-UNICA')


class TestSalida:
    """Tests para el modelo Salida."""

    def test_crear_salida(self, salida, ruta_jul_cusco, bus, conductor):
        assert salida.ruta == ruta_jul_cusco
        assert salida.bus == bus
        assert salida.conductor == conductor
        assert salida.estado == 'PROGRAMADA'
        assert salida.activo is True

    def test_salida_estados_validos(self, ruta_jul_cusco, bus, conductor):
        estados_validos = ['PROGRAMADA', 'EN_CURSO', 'FINALIZADA', 'CANCELADA']
        for estado in estados_validos:
            salida = Salida(
                ruta=ruta_jul_cusco,
                bus=bus,
                conductor=conductor,
                fecha_hora_salida=timezone.now() + timedelta(hours=1),
                estado=estado,
            )
            assert salida.estado == estado


class TestAsiento:
    """Tests para el modelo Asiento."""

    def test_asiento_unico_por_bus(self, bus):
        Asiento.objects.create(bus=bus, numero=99, fila=1, columna=1)
        with pytest.raises(IntegrityError), transaction.atomic():
            Asiento.objects.create(bus=bus, numero=99, fila=2, columna=1)

    def test_asiento_ordenamiento(self, bus):
        # El bus de la fixture ya genera sus asientos (10x4); se añaden números extra
        Asiento.objects.create(bus=bus, numero=45, fila=11, columna=1)
        Asiento.objects.create(bus=bus, numero=42, fila=11, columna=2)
        Asiento.objects.create(bus=bus, numero=48, fila=12, columna=1)

        asientos = list(Asiento.objects.filter(bus=bus).order_by('numero'))
        numeros = [a.numero for a in asientos]
        assert numeros == sorted(numeros)
        assert [a.numero for a in asientos if a.numero >= 42] == [42, 45, 48]
