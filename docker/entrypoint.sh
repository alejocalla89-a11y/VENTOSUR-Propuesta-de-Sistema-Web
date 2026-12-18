#!/bin/sh
# =============================================================================
# ENTRYPOINT - VentoSur
# =============================================================================
# Espera la BD, aplica migraciones, recolecta estáticos y arranca el comando.
# Variables opcionales:
#   RUN_SEED=True  -> carga datos de demostración (solo para demos/staging)
#   RUN_MIGRATE=False -> omite migraciones (útil en entornos gestionados)
# =============================================================================
set -e

echo "==> Esperando base de datos..."
python manage.py wait_for_db --timeout 60 --interval 2

if [ "${RUN_MIGRATE:-True}" != "False" ]; then
    echo "==> Aplicando migraciones..."
    python manage.py migrate --noinput
fi

echo "==> Recolectando archivos estáticos..."
python manage.py collectstatic --noinput --clear

if [ "${RUN_SEED:-False}" = "True" ]; then
    echo "==> Cargando datos iniciales (seed)..."
    python seed.py
fi

echo "==> Iniciando servidor: $*"
exec "$@"
