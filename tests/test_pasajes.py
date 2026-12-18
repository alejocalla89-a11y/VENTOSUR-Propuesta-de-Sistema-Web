"""
Tests para la app Pasajes.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from flota.models import Salida
from pasajes.models import Pasaje

pytestmark = pytest.mark.django_db


class TestPasaje:
    """Tests para el modelo Pasaje."""

    def test_crear_pasaje_vendido(self, pasaje_vendido, salida, user_boletero):
        assert pasaje_vendido.salida == salida
        assert pasaje_vendido.pasajero_dni == '70001111'
        assert pasaje_vendido.pasajero_nombre == 'Ana Flores'
        assert pasaje_vendido.precio == Decimal('45.00')
        assert pasaje_vendido.estado == 'VENDIDO'
        assert pasaje_vendido.vendedor == user_boletero
        assert pasaje_vendido.fecha_emision is not None
        assert 'VENDIDO' in str(pasaje_vendido)

    def test_crear_pasaje_reservado(self, salida, user_boletero, pasaje_vendido):
        """Test reserva con fecha límite automática."""
        asiento = salida.bus.asientos.exclude(id=pasaje_vendido.asiento_id).first()

        pasaje = Pasaje.objects.create(
            salida=salida,
            asiento=asiento,
            pasajero_dni='70002222',
            pasajero_nombre='Luis Ramos',
            precio=salida.ruta.precio_pasaje,
            estado='RESERVADO',
            vendedor=user_boletero,
        )

        assert pasaje.estado == 'RESERVADO'
        assert pasaje.fecha_limite_reserva is not None
        # Debe ser aproximadamente 30 minutos en el futuro
        diff = pasaje.fecha_limite_reserva - timezone.now()
        assert timedelta(minutes=29) < diff < timedelta(minutes=31)

    def test_no_sobreventa_mismo_asiento(self, salida, user_boletero, pasaje_vendido):
        """Test constraint: no se puede vender mismo asiento dos veces."""
        asiento_ocupado = pasaje_vendido.asiento

        with pytest.raises(IntegrityError), transaction.atomic():
            Pasaje.objects.create(
                salida=salida,
                asiento=asiento_ocupado,
                pasajero_dni='99999999',
                pasajero_nombre='Otro Pasajero',
                precio=salida.ruta.precio_pasaje,
                estado='VENDIDO',
                vendedor=user_boletero,
            )

    def test_puede_anular_o_postergar_antes_2h(self, pasaje_vendido, salida):
        """Test propiedad puede_anular_o_postergar: True si > 2h."""
        # La salida es en 6 horas, debe poder anular
        assert pasaje_vendido.puede_anular_o_postergar is True

    def test_no_puede_anular_despues_2h(self, salida, user_boletero):
        """Test propiedad puede_anular_o_postergar: False si < 2h."""
        # Crear salida en 1 hora
        salida_cercana = salida.__class__.objects.create(
            ruta=salida.ruta,
            bus=salida.bus,
            conductor=salida.conductor,
            fecha_hora_salida=timezone.now() + timedelta(hours=1),
            estado='PROGRAMADA',
        )

        pasaje = Pasaje.objects.create(
            salida=salida_cercana,
            asiento=salida_cercana.bus.asientos.first(),
            pasajero_dni='88888888',
            pasajero_nombre='Test Cercano',
            precio=salida.ruta.precio_pasaje,
            estado='VENDIDO',
            vendedor=user_boletero,
        )

        assert pasaje.puede_anular_o_postergar is False

    def test_no_puede_anular_si_anulado(self, pasaje_vendido):
        pasaje_vendido.estado = 'ANULADO'
        pasaje_vendido.save()
        assert pasaje_vendido.puede_anular_o_postergar is False

    def test_no_puede_anular_si_postergado(self, pasaje_vendido):
        pasaje_vendido.estado = 'POSTERGADO'
        pasaje_vendido.save()
        assert pasaje_vendido.puede_anular_o_postergar is False


class TestPasajeEstados:
    """Tests para transiciones de estado."""

    def test_estados_validos(self):
        estados = ['RESERVADO', 'VENDIDO', 'ANULADO', 'POSTERGADO']
        for estado in estados:
            # Solo verificamos que son choices válidos
            assert estado in dict(Pasaje.ESTADOS)


class TestPasajePostergacion:
    """Tests para lógica de postergación."""

    def test_postergar_crea_nuevo_pasaje(self, pasaje_vendido, salida, user_boletero, ruta_jul_cusco, bus, conductor):
        """Test que postergar crea un nuevo pasaje VENDIDO en otra salida."""
        # Crear segunda salida misma ruta
        salida2 = Salida.objects.create(
            ruta=salida.ruta,
            bus=bus,
            conductor=conductor,
            fecha_hora_salida=timezone.now() + timedelta(hours=12),
            estado='PROGRAMADA',
        )

        # Verificar que hay asientos libres en salida2
        asientos_libres = salida2.bus.asientos.exclude(
            id__in=salida2.pasajes.filter(estado__in=['VENDIDO', 'RESERVADO']).values_list('asiento_id', flat=True)
        )
        assert asientos_libres.exists()

        # Postergar
        pasaje_vendido.estado = 'POSTERGADO'
        pasaje_vendido.observacion = f'Postergado a salida #{salida2.id}'
        pasaje_vendido.save()

        nuevo_pasaje = Pasaje.objects.create(
            salida=salida2,
            asiento=asientos_libres.first(),
            pasajero_dni=pasaje_vendido.pasajero_dni,
            pasajero_nombre=pasaje_vendido.pasajero_nombre,
            pasajero_telefono=pasaje_vendido.pasajero_telefono,
            precio=pasaje_vendido.precio,
            estado='VENDIDO',
            vendedor=user_boletero,
            pasaje_anterior=pasaje_vendido,
            observacion=f'Reprogramado desde boleto #{pasaje_vendido.id}',
        )

        assert nuevo_pasaje.pasaje_anterior == pasaje_vendido
        assert nuevo_pasaje.estado == 'VENDIDO'
        assert pasaje_vendido.estado == 'POSTERGADO'
        assert pasaje_vendido.pasaje_postergado_a == nuevo_pasaje
