"""
Tests para la app Finanzas.
"""

from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from encomiendas.models import Encomienda
from finanzas.models import Alerta, CierreCaja
from pasajes.models import Pasaje

pytestmark = pytest.mark.django_db


class TestCierreCaja:
    """Tests para el modelo CierreCaja."""

    def test_crear_cierre_caja(self, user_boletero, agencia_juliaca):
        cierre = CierreCaja.objects.create(
            fecha=timezone.localdate(),
            usuario=user_boletero,
            agencia=agencia_juliaca,
            total_pasajes=Decimal('1000.00'),
            total_encomiendas=Decimal('500.00'),
            total_anulaciones=Decimal('50.00'),
            monto_neto=Decimal('1450.00'),
            observaciones='Cierre normal',
        )

        assert cierre.fecha == timezone.localdate()
        assert cierre.usuario == user_boletero
        assert cierre.agencia == agencia_juliaca
        assert cierre.monto_neto == Decimal('1450.00')
        assert 'Cierre' in str(cierre)

    def test_cierre_unico_por_usuario_fecha_agencia(self, user_boletero, agencia_juliaca):
        """Test constraint unique: un cierre por usuario/fecha/agencia."""
        CierreCaja.objects.create(
            fecha=timezone.localdate(),
            usuario=user_boletero,
            agencia=agencia_juliaca,
            total_pasajes=Decimal('100.00'),
            total_encomiendas=Decimal('50.00'),
            total_anulaciones=Decimal('0.00'),
            monto_neto=Decimal('150.00'),
        )

        with pytest.raises(IntegrityError), transaction.atomic():
            CierreCaja.objects.create(
                fecha=timezone.localdate(),
                usuario=user_boletero,
                agencia=agencia_juliaca,
                total_pasajes=Decimal('200.00'),
                total_encomiendas=Decimal('100.00'),
                total_anulaciones=Decimal('10.00'),
                monto_neto=Decimal('290.00'),
            )

    def test_multiples_cierres_diferentes_usuarios(self, user_boletero, user_encomiendas, agencia_juliaca):
        """Test que diferentes usuarios pueden cerrar misma fecha/agencia."""
        CierreCaja.objects.create(
            fecha=timezone.localdate(),
            usuario=user_boletero,
            agencia=agencia_juliaca,
            total_pasajes=Decimal('100.00'),
            monto_neto=Decimal('100.00'),
        )

        # Otro usuario puede cerrar
        cierre2 = CierreCaja.objects.create(
            fecha=timezone.localdate(),
            usuario=user_encomiendas,
            agencia=agencia_juliaca,
            total_encomiendas=Decimal('200.00'),
            monto_neto=Decimal('200.00'),
        )

        assert cierre2.usuario == user_encomiendas


class TestAlerta:
    """Tests para el modelo Alerta."""

    def test_crear_alerta(self):
        alerta = Alerta.objects.create(mensaje='Test alerta', nivel='WARNING')

        assert alerta.mensaje == 'Test alerta'
        assert alerta.nivel == 'WARNING'
        assert alerta.leida is False
        assert alerta.fecha_creacion is not None
        assert '[WARNING]' in str(alerta)

    def test_niveles_validos(self):
        for nivel in ['INFO', 'WARNING', 'DANGER']:
            alerta = Alerta.objects.create(mensaje=f'Test {nivel}', nivel=nivel)
            assert alerta.nivel == nivel

    def test_ordenamiento_fecha_desc(self):
        """Test ordenamiento por fecha descendente."""
        a1 = Alerta.objects.create(mensaje='Primera', nivel='INFO')
        a2 = Alerta.objects.create(mensaje='Segunda', nivel='WARNING')
        a3 = Alerta.objects.create(mensaje='Tercera', nivel='DANGER')

        alertas = list(Alerta.objects.all())
        assert alertas[0] == a3  # Más reciente primero
        assert alertas[1] == a2
        assert alertas[2] == a1


class TestDashboardCalculos:
    """Tests para cálculos del dashboard."""

    def test_ingresos_pasajes_hoy(self, pasaje_vendido, salida, user_boletero):
        """Test agregación de ingresos de pasajes vendidos hoy."""
        # Crear más pasajes vendidos hoy
        Pasaje.objects.create(
            salida=salida,
            asiento=salida.bus.asientos.exclude(id=pasaje_vendido.asiento_id).first(),
            pasajero_dni='70002222',
            pasajero_nombre='Luis Ramos',
            precio=salida.ruta.precio_pasaje,
            estado='VENDIDO',
            vendedor=user_boletero,
        )

        total = Pasaje.objects.filter(fecha_emision__date=timezone.localdate(), estado='VENDIDO').aggregate(
            total=Sum('precio')
        )['total']

        expected = salida.ruta.precio_pasaje * 2
        assert total == expected

    def test_ingresos_encomiendas_hoy(self, encomienda_recibida, ruta_jul_cusco, salida, user_encomiendas):
        """Test agregación de ingresos de encomiendas hoy."""
        Encomienda.objects.create(
            ruta=ruta_jul_cusco,
            salida=salida,
            remitente_dni='99999999',
            remitente_nombre='Otro Remitente',
            destinatario_dni='88888888',
            destinatario_nombre='Otro Destinatario',
            descripcion='Otra encomienda',
            peso_kg=Decimal('2.00'),
            estado='RECIBIDA',
            encargado=user_encomiendas,
        )

        total = Encomienda.objects.filter(fecha_registro__date=timezone.localdate(), activo=True).aggregate(
            total=Sum('monto')
        )['total']

        assert total is not None
        assert total > 0
