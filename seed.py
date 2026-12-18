"""
Carga de datos de demostración para VentoSur.

Uso:
    python seed.py

Es idempotente: puede ejecutarse varias veces sin duplicar registros
(las salidas se crean una vez por día y viaje).

Usuarios creados (contraseña para todos: 123456):
    - admin          (ADMIN)
    - jefe_juliaca   (JEFE)
    - boletero1      (BOLETERO)
    - encomiendas1   (ENCOMIENDAS)

ADVERTENCIA: solo para desarrollo, demos o staging. No ejecutar en producción
con datos reales (las contraseñas son débiles y conocidas).
"""

import os
from datetime import timedelta
from decimal import Decimal

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.db import transaction  # noqa: E402
from django.utils import timezone  # noqa: E402

from encomiendas.models import Encomienda  # noqa: E402
from finanzas.models import Alerta  # noqa: E402
from flota.models import Agencia, Bus, Conductor, Ruta, Salida  # noqa: E402
from pasajes.models import Pasaje  # noqa: E402
from usuarios.models import Usuario  # noqa: E402

PASSWORD_DEMO = '123456'


def _salida_programada(ruta, bus, conductor, fecha_hora):
    """Crea (o reutiliza) una salida programada en una fecha/hora concreta."""
    salida, _ = Salida.objects.get_or_create(
        ruta=ruta,
        bus=bus,
        conductor=conductor,
        fecha_hora_salida=fecha_hora,
        defaults={'estado': 'PROGRAMADA'},
    )
    return salida


@transaction.atomic
def run_seed():
    print('Iniciando carga de datos de demostración...')

    # -------------------------------------------------------------------------
    # 1. Agencias
    # -------------------------------------------------------------------------
    agencias_data = [
        ('Terminal Central Juliaca', 'Juliaca', 'Av. Circunvalación 450', '051-321001'),
        ('Agencia Puno', 'Puno', 'Av. Simón Bolívar 120', '051-351002'),
        ('Terminal Cusco', 'Cusco', 'Av. Velasco Astete 890', '084-221003'),
        ('Terminal Arequipa', 'Arequipa', 'Av. Arturo Ibáñez 310', '054-421004'),
    ]
    agencias = {}
    for nombre, ciudad, direccion, telefono in agencias_data:
        agencia, _ = Agencia.objects.get_or_create(
            nombre=nombre,
            defaults={'ciudad': ciudad, 'direccion': direccion, 'telefono': telefono},
        )
        agencias[ciudad] = agencia

    juliaca = agencias['Juliaca']
    puno = agencias['Puno']
    cusco = agencias['Cusco']
    arequipa = agencias['Arequipa']

    # -------------------------------------------------------------------------
    # 2. Usuarios por rol
    # -------------------------------------------------------------------------
    usuarios_data = [
        # username, rol, agencia, dni, nombres, apellidos, is_staff, is_superuser
        ('admin', 'ADMIN', juliaca, '10000001', 'Administrador', 'Sistema', True, True),
        ('jefe_juliaca', 'JEFE', juliaca, '10000002', 'Lucía', 'Quispe', False, False),
        ('boletero1', 'BOLETERO', juliaca, '10000003', 'Marco', 'Ticona', False, False),
        ('encomiendas1', 'ENCOMIENDAS', juliaca, '10000004', 'Rosa', 'Mamani', False, False),
    ]
    usuarios = {}
    for username, rol, agencia, dni, first, last, is_staff, is_super in usuarios_data:
        user, created = Usuario.objects.get_or_create(
            username=username,
            defaults={
                'rol': rol,
                'agencia': agencia,
                'dni': dni,
                'first_name': first,
                'last_name': last,
                'is_staff': is_staff,
                'is_superuser': is_super,
            },
        )
        if created:
            user.set_password(PASSWORD_DEMO)
        user.rol = rol
        user.agencia = agencia
        user.dni = dni
        user.first_name = first
        user.last_name = last
        user.is_staff = is_staff
        user.is_superuser = is_super
        user.is_active = True
        user.save()
        usuarios[username] = user

    # -------------------------------------------------------------------------
    # 3. Rutas
    # -------------------------------------------------------------------------
    r_jul_cus, _ = Ruta.objects.get_or_create(
        origen=juliaca,
        destino=cusco,
        defaults={
            'precio_pasaje': Decimal('45.00'),
            'tarifa_base_encomienda': Decimal('8.00'),
            'tarifa_kg_encomienda': Decimal('3.00'),
            'duracion_horas': Decimal('6.0'),
        },
    )
    r_jul_aqp, _ = Ruta.objects.get_or_create(
        origen=juliaca,
        destino=arequipa,
        defaults={
            'precio_pasaje': Decimal('40.00'),
            'tarifa_base_encomienda': Decimal('7.00'),
            'tarifa_kg_encomienda': Decimal('2.50'),
            'duracion_horas': Decimal('5.0'),
        },
    )
    r_jul_pun, _ = Ruta.objects.get_or_create(
        origen=juliaca,
        destino=puno,
        defaults={
            'precio_pasaje': Decimal('10.00'),
            'tarifa_base_encomienda': Decimal('5.00'),
            'tarifa_kg_encomienda': Decimal('1.50'),
            'duracion_horas': Decimal('1.0'),
        },
    )

    # -------------------------------------------------------------------------
    # 4. Buses (generan su croquis de asientos automáticamente al crearse)
    # -------------------------------------------------------------------------
    bus1, _ = Bus.objects.get_or_create(
        placa='Z1A-901', defaults={'modelo': 'Marcopolo G7', 'filas': 10, 'columnas': 4}
    )
    bus2, _ = Bus.objects.get_or_create(placa='Z2B-902', defaults={'modelo': 'Irizar i6', 'filas': 8, 'columnas': 4})
    bus3, _ = Bus.objects.get_or_create(placa='Z3C-903', defaults={'modelo': 'Modasa Zeus', 'filas': 9, 'columnas': 4})

    # -------------------------------------------------------------------------
    # 5. Conductores
    # -------------------------------------------------------------------------
    cond1, _ = Conductor.objects.get_or_create(
        dni='40112233', defaults={'nombres': 'Jorge Paredes', 'licencia': 'Q40112233', 'telefono': '951111111'}
    )
    cond2, _ = Conductor.objects.get_or_create(
        dni='40223344', defaults={'nombres': 'Raúl Condori', 'licencia': 'Q40223344', 'telefono': '951222222'}
    )
    cond3, _ = Conductor.objects.get_or_create(
        dni='40334455', defaults={'nombres': 'Pedro Huanca', 'licencia': 'Q40334455', 'telefono': '951333333'}
    )

    # -------------------------------------------------------------------------
    # 6. Salidas programadas (una por día y viaje -> idempotente)
    # -------------------------------------------------------------------------
    ahora = timezone.localtime().replace(second=0, microsecond=0)
    sal1 = _salida_programada(r_jul_cus, bus1, cond1, (ahora + timedelta(hours=6)).replace(minute=0))
    sal2 = _salida_programada(r_jul_aqp, bus2, cond2, (ahora + timedelta(hours=10)).replace(minute=30))
    sal3 = _salida_programada(r_jul_pun, bus3, cond3, (ahora + timedelta(days=1, hours=4)).replace(minute=0))

    # -------------------------------------------------------------------------
    # 7. Pasajes de ejemplo (si aún no existe ninguno)
    # -------------------------------------------------------------------------
    pasajes_creados = 0
    if not Pasaje.objects.exists():
        asientos_bus1 = list(bus1.asientos.all()[:5])
        pasajeros = [
            ('70001111', 'Ana Flores', '980111111', 'VENDIDO'),
            ('70002222', 'Luis Ramos', '980222222', 'VENDIDO'),
            ('70003333', 'Sofía Apaza', '980333333', 'RESERVADO'),
            ('70004444', 'Diego Chura', '980444444', 'VENDIDO'),
            ('70005555', 'Elena Cruz', '980555555', 'ANULADO'),
        ]
        for asiento, (dni, nom, tel, est) in zip(asientos_bus1, pasajeros, strict=False):
            Pasaje.objects.create(
                salida=sal1,
                asiento=asiento,
                pasajero_dni=dni,
                pasajero_nombre=nom,
                pasajero_telefono=tel,
                precio=r_jul_cus.precio_pasaje,
                estado=est,
                vendedor=usuarios['boletero1'],
            )
            pasajes_creados += 1

    # -------------------------------------------------------------------------
    # 8. Encomiendas de ejemplo (una por cada estado)
    # -------------------------------------------------------------------------
    encomiendas = []
    if not Encomienda.objects.exists():
        encomiendas_data = [
            (
                r_jul_cus,
                sal1,
                '71111111',
                'Mateo Silva',
                '72222222',
                'Valeria Soto',
                'Caja con repuestos',
                Decimal('4.50'),
                'RECIBIDA',
            ),
            (
                r_jul_aqp,
                sal2,
                '71111112',
                'Carmen Díaz',
                '72222223',
                'Hugo Vargas',
                'Sobre documentos',
                Decimal('0.50'),
                'EN_TRANSITO',
            ),
            (
                r_jul_cus,
                sal1,
                '71111113',
                'Óscar León',
                '72222224',
                'Nadia Rojas',
                'Paquete ropa',
                Decimal('8.00'),
                'EN_DESTINO',
            ),
            (
                r_jul_pun,
                sal3,
                '71111114',
                'Julia Vega',
                '72222225',
                'Renato Paz',
                'Equipo de cómputo',
                Decimal('6.20'),
                'ENTREGADA',
            ),
        ]
        for ruta, sal, r_dni, r_nom, d_dni, d_nom, desc, peso, est in encomiendas_data:
            encomiendas.append(
                Encomienda.objects.create(
                    ruta=ruta,
                    salida=sal,
                    remitente_dni=r_dni,
                    remitente_nombre=r_nom,
                    destinatario_dni=d_dni,
                    destinatario_nombre=d_nom,
                    descripcion=desc,
                    peso_kg=peso,
                    estado=est,
                    encargado=usuarios['encomiendas1'],
                )
            )
    else:
        encomiendas = list(Encomienda.objects.order_by('id')[:4])

    # -------------------------------------------------------------------------
    # 9. Alertas internas de ejemplo
    # -------------------------------------------------------------------------
    if not Alerta.objects.exists() and encomiendas:
        Alerta.objects.create(
            mensaje='La reserva del asiento 3 en la ruta Juliaca → Cusco vence pronto.',
            nivel='WARNING',
        )
        Alerta.objects.create(
            mensaje=f'Encomienda {encomiendas[min(2, len(encomiendas) - 1)].codigo_guia} '
            'se encuentra en destino lista para entrega.',
            nivel='INFO',
        )

    print('Datos de demostración cargados correctamente.')
    print(f'  - Pasajes nuevos: {pasajes_creados}')
    print('Usuarios creados (contraseña para todos: 123456):')
    print('  - admin (Administrador)')
    print('  - jefe_juliaca (Jefe de Agencia)')
    print('  - boletero1 (Boletero)')
    print('  - encomiendas1 (Encargado de Encomiendas)')


if __name__ == '__main__':
    run_seed()
