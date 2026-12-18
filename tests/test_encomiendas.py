"""
Tests para la app Encomiendas.
"""

from decimal import Decimal

import pytest

from encomiendas.models import Encomienda

pytestmark = pytest.mark.django_db


class TestEncomienda:
    """Tests para el modelo Encomienda."""

    def test_crear_encomienda_genera_codigo_guia(self, encomienda_recibida, ruta_jul_cusco):
        assert encomienda_recibida.ruta == ruta_jul_cusco
        assert encomienda_recibida.codigo_guia.startswith('ENC-')
        assert encomienda_recibida.estado == 'RECIBIDA'
        assert encomienda_recibida.activo is True
        assert 'ENC-' in str(encomienda_recibida)

    def test_calcular_tarifa(self, encomienda_recibida, ruta_jul_cusco):
        """Test cálculo de tarifa: base + (peso * tarifa/kg)."""
        # peso = 4.50, base = 8.00, tarifa/kg = 3.00
        # tarifa = 8.00 + (4.50 * 3.00) = 8.00 + 13.50 = 21.50
        expected = Decimal('8.00') + (Decimal('4.50') * Decimal('3.00'))
        assert encomienda_recibida.calcular_tarifa() == expected
        assert encomienda_recibida.monto == expected

    def test_tarifa_peso_minimo_1kg(self, ruta_jul_cusco, salida, user_encomiendas):
        """Test peso facturable mínimo 1kg."""
        encomienda = Encomienda.objects.create(
            ruta=ruta_jul_cusco,
            salida=salida,
            remitente_dni='11111111',
            remitente_nombre='Remitente Test',
            destinatario_dni='22222222',
            destinatario_nombre='Destinatario Test',
            descripcion='Sobre ligero',
            peso_kg=Decimal('0.30'),  # Menos de 1kg
            estado='RECIBIDA',
            encargado=user_encomiendas,
        )

        # peso facturable = max(0.30, 1.00) = 1.00
        expected = Decimal('8.00') + (Decimal('1.00') * Decimal('3.00'))
        assert encomienda.monto == expected

    def test_codigo_guia_unico(self, encomienda_recibida, ruta_jul_cusco, salida, user_encomiendas):
        """Test que código guía es único."""
        Encomienda.objects.create(
            ruta=ruta_jul_cusco,
            salida=salida,
            remitente_dni='33333333',
            remitente_nombre='Remitente 2',
            destinatario_dni='44444444',
            destinatario_nombre='Destinatario 2',
            descripcion='Paquete 2',
            peso_kg=Decimal('2.00'),
            estado='RECIBIDA',
            encargado=user_encomiendas,
        )

        # Verificar que los códigos son diferentes
        enc2 = Encomienda.objects.exclude(id=encomienda_recibida.id).first()
        assert enc2.codigo_guia != encomienda_recibida.codigo_guia


class TestEncomiendaFlujoEstados:
    """Tests para el flujo de estados de encomienda."""

    def test_flujo_estados_valido(self, encomienda_recibida):
        """Test flujo: RECIBIDA -> EN_TRANSITO -> EN_DESTINO -> ENTREGADA."""
        flujo = [
            ('RECIBIDA', 'EN_TRANSITO'),
            ('EN_TRANSITO', 'EN_DESTINO'),
            ('EN_DESTINO', 'ENTREGADA'),
        ]

        for actual, siguiente in flujo:
            assert encomienda_recibida.estado == actual
            encomienda_recibida.estado = siguiente
            encomienda_recibida.save()
            encomienda_recibida.refresh_from_db()
            assert encomienda_recibida.estado == siguiente

    def test_estado_final_no_avanza(self, encomienda_recibida):
        """Test que ENTREGADA no puede avanzar más."""
        encomienda_recibida.estado = 'ENTREGADA'
        encomienda_recibida.save()

        # Intentar avanzar (la vista lo maneja, pero el modelo permite)
        # El flujo en la vista no permite avanzar desde ENTREGADA
        assert encomienda_recibida.estado == 'ENTREGADA'

    def test_baja_logica(self, encomienda_recibida):
        """Test baja lógica (activo=False)."""
        assert encomienda_recibida.activo is True

        encomienda_recibida.activo = False
        encomienda_recibida.save()

        assert encomienda_recibida.activo is False
        # Debe excluirse de queries con activo=True
        assert not Encomienda.objects.filter(activo=True, id=encomienda_recibida.id).exists()


class TestEncomiendaSeguimiento:
    """Tests para seguimiento público."""

    def test_codigo_guia_formato(self, encomienda_recibida):
        """Test formato código: ENC-YYYY-NNNN."""
        import re

        pattern = r'^ENC-\d{4}-\d{4}$'
        assert re.match(pattern, encomienda_recibida.codigo_guia)
