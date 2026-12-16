import os
import django
from datetime import timedelta
from decimal import Decimal

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.utils import timezone
from usuarios.models import Usuario
from flota.models import Agencia, Ruta, Bus, Conductor, Salida
from pasajes.models import Pasaje
from encomiendas.models import Encomienda
from finanzas.models import Alerta

def run_seed():
    print("Iniciando carga de datos ficticios...")

    # 1. Agencias
    juliaca, _ = Agencia.objects.get_or_create(
        nombre="Terminal Central Juliaca",
        defaults={"ciudad": "Juliaca", "direccion": "Av. Circunvalación 450", "telefono": "051-321001"}
    )
    puno, _ = Agencia.objects.get_or_create(
        nombre="Agencia Puno",
        defaults={"ciudad": "Puno", "direccion": "Av. Simón Bolívar 120", "telefono": "051-351002"}
    )
    cusco, _ = Agencia.objects.get_or_create(
        nombre="Terminal Cusco",
        defaults={"ciudad": "Cusco", "direccion": "Av. Velasco Astete 890", "telefono": "084-221003"}
    )
    arequipa, _ = Agencia.objects.get_or_create(
        nombre="Terminal Arequipa",
        defaults={"ciudad": "Arequipa", "direccion": "Av. Arturo Ibáñez 310", "telefono": "054-421004"}
    )

    # 2. Usuarios por rol (contraseña para todos: 123456)
    usuarios_data = [
        ("admin", "ADMIN", juliaca, "10000001", "Administrador", "", True, True),
        ("jefe_juliaca", "JEFE", juliaca, "10000002", "Lucía", "Quispe", False, False),
        ("boletero1", "BOLETERO", juliaca, "10000003", "Marco", "Ticona", False, False),
        ("encomiendas1", "ENCOMIENDAS", juliaca, "10000004", "Rosa", "Mamani", False, False),
    ]
    usuarios = {}
    for username, rol, agencia, dni, first, last, is_staff, is_super in usuarios_data:
        user, created = Usuario.objects.get_or_create(
            username=username,
            defaults={
                "rol": rol,
                "agencia": agencia,
                "dni": dni,
                "first_name": first,
                "last_name": last,
                "is_staff": is_staff,
                "is_superuser": is_super,
            }
        )
        if created:
            user.set_password("123456")
        else:
            user.first_name = first
            user.last_name = last
        user.save()
        usuarios[username] = user

    # 3. Rutas
    r_jul_cus, _ = Ruta.objects.get_or_create(
        origen=juliaca, destino=cusco,
        defaults={
            "precio_pasaje": Decimal("45.00"),
            "tarifa_base_encomienda": Decimal("8.00"),
            "tarifa_kg_encomienda": Decimal("3.00"),
            "duracion_horas": Decimal("6.0")
        }
    )
    r_jul_aqp, _ = Ruta.objects.get_or_create(
        origen=juliaca, destino=arequipa,
        defaults={
            "precio_pasaje": Decimal("40.00"),
            "tarifa_base_encomienda": Decimal("7.00"),
            "tarifa_kg_encomienda": Decimal("2.50"),
            "duracion_horas": Decimal("5.0")
        }
    )
    r_jul_pun, _ = Ruta.objects.get_or_create(
        origen=juliaca, destino=puno,
        defaults={
            "precio_pasaje": Decimal("10.00"),
            "tarifa_base_encomienda": Decimal("5.00"),
            "tarifa_kg_encomienda": Decimal("1.50"),
            "duracion_horas": Decimal("1.0")
        }
    )

    # 4. Buses (generan su croquis de asientos automáticamente)
    bus1, _ = Bus.objects.get_or_create(placa="Z1A-901", defaults={"modelo": "Marcopolo G7", "filas": 10, "columnas": 4})
    bus2, _ = Bus.objects.get_or_create(placa="Z2B-902", defaults={"modelo": "Irizar i6", "filas": 8, "columnas": 4})
    bus3, _ = Bus.objects.get_or_create(placa="Z3C-903", defaults={"modelo": "Modasa Zeus", "filas": 9, "columnas": 4})

    # 5. Conductores
    cond1, _ = Conductor.objects.get_or_create(dni="40112233", defaults={"nombres": "Jorge Paredes", "licencia": "Q40112233", "telefono": "951111111"})
    cond2, _ = Conductor.objects.get_or_create(dni="40223344", defaults={"nombres": "Raúl Condori", "licencia": "Q40223344", "telefono": "951222222"})
    cond3, _ = Conductor.objects.get_or_create(dni="40334455", defaults={"nombres": "Pedro Huanca", "licencia": "Q40334455", "telefono": "951333333"})

    # 6. Salidas programadas
    ahora = timezone.now()
    sal1, _ = Salida.objects.get_or_create(
        ruta=r_jul_cus, bus=bus1, conductor=cond1,
        fecha_hora_salida=(ahora + timedelta(hours=6)).replace(minute=0, second=0, microsecond=0),
        defaults={"estado": "PROGRAMADA"}
    )
    sal2, _ = Salida.objects.get_or_create(
        ruta=r_jul_aqp, bus=bus2, conductor=cond2,
        fecha_hora_salida=(ahora + timedelta(hours=10)).replace(minute=30, second=0, microsecond=0),
        defaults={"estado": "PROGRAMADA"}
    )
    sal3, _ = Salida.objects.get_or_create(
        ruta=r_jul_pun, bus=bus3, conductor=cond3,
        fecha_hora_salida=(ahora + timedelta(days=1, hours=4)).replace(minute=0, second=0, microsecond=0),
        defaults={"estado": "PROGRAMADA"}
    )

    # 7. Pasajes ficticios (si no hay ninguno aún)
    if not Pasaje.objects.exists():
        asientos_bus1 = list(bus1.asientos.all()[:5])
        pasajeros = [
            ("70001111", "Ana Flores", "980111111", "VENDIDO"),
            ("70002222", "Luis Ramos", "980222222", "VENDIDO"),
            ("70003333", "Sofía Apaza", "980333333", "RESERVADO"),
            ("70004444", "Diego Chura", "980444444", "VENDIDO"),
            ("70005555", "Elena Cruz", "980555555", "ANULADO"),
        ]
        for asiento, (dni, nom, tel, est) in zip(asientos_bus1, pasajeros):
            Pasaje.objects.create(
                salida=sal1,
                asiento=asiento,
                pasajero_dni=dni,
                pasajero_nombre=nom,
                pasajero_telefono=tel,
                precio=r_jul_cus.precio_pasaje,
                estado=est,
                vendedor=usuarios["boletero1"]
            )

    # 8. Encomiendas ficticias (una en cada estado)
    if not Encomienda.objects.exists():
        encomiendas_data = [
            (r_jul_cus, sal1, "71111111", "Mateo Silva", "72222222", "Valeria Soto", "Caja con repuestos", Decimal("4.50"), "RECIBIDA"),
            (r_jul_aqp, sal2, "71111112", "Carmen Díaz", "72222223", "Hugo Vargas", "Sobre documentos", Decimal("0.50"), "EN_TRANSITO"),
            (r_jul_cus, sal1, "71111113", "Óscar León", "72222224", "Nadia Rojas", "Paquete ropa", Decimal("8.00"), "EN_DESTINO"),
            (r_jul_pun, sal3, "71111114", "Julia Vega", "72222225", "Renato Paz", "Equipo de cómputo", Decimal("6.20"), "ENTREGADA"),
        ]
        for ruta, sal, r_dni, r_nom, d_dni, d_nom, desc, peso, est in encomiendas_data:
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
                encargado=usuarios["encomiendas1"]
            )

    # 9. Alertas internas de ejemplo
    if not Alerta.objects.exists():
        Alerta.objects.create(mensaje="La reserva del asiento 3 en la ruta Juliaca → Cusco vence pronto.", nivel="WARNING")
        Alerta.objects.create(mensaje="Encomienda ENC-2026-0003 se encuentra en destino lista para entrega.", nivel="INFO")

    print("¡Datos ficticios cargados correctamente!")
    print("Usuarios creados (contraseña para todos: 123456):")
    print(" - admin (Administrador)")
    print(" - jefe_juliaca (Jefe de Agencia)")
    print(" - boletero1 (Boletero)")
    print(" - encomiendas1 (Encargado de Encomiendas)")

if __name__ == "__main__":
    run_seed()