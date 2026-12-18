"""
Comando de gestión: espera hasta que la base de datos esté disponible.

Uso:
    python manage.py wait_for_db
    python manage.py wait_for_db --timeout 120 --interval 2
"""

import time

from django.core.management.base import BaseCommand
from django.db import connections
from django.db.utils import OperationalError


class Command(BaseCommand):
    help = 'Espera a que la base de datos esté disponible antes de continuar.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--timeout',
            type=int,
            default=60,
            help='Tiempo máximo de espera en segundos (default: 60).',
        )
        parser.add_argument(
            '--interval',
            type=int,
            default=2,
            help='Intervalo entre intentos en segundos (default: 2).',
        )

    def handle(self, *args, **options):
        timeout = options['timeout']
        interval = options['interval']
        start = time.monotonic()

        self.stdout.write('Esperando a que la base de datos esté disponible...')

        while True:
            try:
                conn = connections['default']
                conn.ensure_connection()
                self.stdout.write(self.style.SUCCESS('Base de datos disponible.'))
                return
            except OperationalError as exc:
                elapsed = time.monotonic() - start
                if elapsed >= timeout:
                    self.stderr.write(
                        self.style.ERROR(f'Tiempo agotado ({timeout}s) esperando la base de datos: {exc}')
                    )
                    raise SystemExit(1)
                self.stdout.write(f'  BD no lista aún ({elapsed:.0f}s)... reintentando en {interval}s')
                time.sleep(interval)
