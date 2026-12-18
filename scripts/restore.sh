#!/usr/bin/env bash
# =============================================================================
# RESTORE - VentoSur (Producción)
# =============================================================================
# Restaura un respaldo SQL generado por scripts/backup.sh.
# Uso:
#   bash scripts/restore.sh docker/backups/db_ventosur_20260101_023000.sql.gz
# =============================================================================
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${ENV_FILE:-$ROOT_DIR/.env.prod}"
COMPOSE=(docker compose -f "$ROOT_DIR/docker/docker-compose.prod.yml" --env-file "$ENV_FILE")

env_get() {
    local key="$1" default="${2:-}"
    local value
    value="$(grep -E "^${key}=" "$ENV_FILE" | tail -n 1 | cut -d= -f2- | tr -d '\r' || true)"
    value="${value%\"}"; value="${value#\"}"
    value="${value%\'}"; value="${value#\'}"
    printf '%s' "${value:-$default}"
}

if [[ $# -lt 1 ]]; then
    echo "Uso: bash scripts/restore.sh <archivo.sql.gz>" >&2
    exit 1
fi

BACKUP_FILE="$1"
if [[ ! -f "$BACKUP_FILE" ]]; then
    echo "ERROR: no existe el archivo $BACKUP_FILE" >&2
    exit 1
fi
if [[ ! -f "$ENV_FILE" ]]; then
    echo "ERROR: no se encontró $ENV_FILE" >&2
    exit 1
fi

DB_NAME="$(env_get DB_NAME ventosur)"
DB_USER="$(env_get DB_USER ventosur)"

read -r -p "Esto SOBRESCRIBIRÁ la base de datos '$DB_NAME'. ¿Continuar? [s/N] " respuesta
case "$respuesta" in
    s|S|si|Si|SI|y|Y) ;;
    *) echo "Cancelado."; exit 0 ;;
esac

echo "==> Restaurando $BACKUP_FILE en '$DB_NAME'..."
gunzip -c "$BACKUP_FILE" | "${COMPOSE[@]}" exec -T db psql -v ON_ERROR_STOP=1 -U "$DB_USER" -d "$DB_NAME"
echo "==> Restauración completada. Reinicia la app: docker compose -f docker/docker-compose.prod.yml restart web"
