#!/usr/bin/env bash
# =============================================================================
# BACKUP - VentoSur (Producción)
# =============================================================================
# Genera un respaldo comprimido de PostgreSQL y de los archivos media.
# Uso:
#   bash scripts/backup.sh
#   ENV_FILE=/ruta/.env.prod BACKUP_DIR=/mnt/backups bash scripts/backup.sh
#
# Cron sugerido (diario 02:30):
#   30 2 * * * cd /opt/ventosur && bash scripts/backup.sh >> logs/backup.log 2>&1
# =============================================================================
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${ENV_FILE:-$ROOT_DIR/.env.prod}"
BACKUP_DIR="${BACKUP_DIR:-$ROOT_DIR/docker/backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
COMPOSE=(docker compose -f "$ROOT_DIR/docker/docker-compose.prod.yml" --env-file "$ENV_FILE")

env_get() {
    local key="$1" default="${2:-}"
    local value
    value="$(grep -E "^${key}=" "$ENV_FILE" | tail -n 1 | cut -d= -f2- | tr -d '\r' || true)"
    # Quitar comillas envolventes si existen
    value="${value%\"}"; value="${value#\"}"
    value="${value%\'}"; value="${value#\'}"
    printf '%s' "${value:-$default}"
}

if [[ ! -f "$ENV_FILE" ]]; then
    echo "ERROR: no se encontró $ENV_FILE" >&2
    exit 1
fi

DB_NAME="$(env_get DB_NAME ventosur)"
DB_USER="$(env_get DB_USER ventosur)"

if ! "${COMPOSE[@]}" ps --status running --services 2>/dev/null | grep -qx "db"; then
    echo "ERROR: el contenedor de base de datos no está en ejecución." >&2
    exit 1
fi

mkdir -p "$BACKUP_DIR"
TS="$(date +%Y%m%d_%H%M%S)"
DB_FILE="$BACKUP_DIR/db_${DB_NAME}_${TS}.sql.gz"
MEDIA_FILE="$BACKUP_DIR/media_${TS}.tar.gz"

echo "==> Respaldando base de datos '$DB_NAME'..."
"${COMPOSE[@]}" exec -T db pg_dump -U "$DB_USER" -d "$DB_NAME" --clean --if-exists --no-owner | gzip -9 > "$DB_FILE"
chmod 600 "$DB_FILE" 2>/dev/null || true

if "${COMPOSE[@]}" ps --status running --services 2>/dev/null | grep -qx "web"; then
    echo "==> Respaldando archivos media..."
    "${COMPOSE[@]}" exec -T web tar czf - -C /app/media . > "$MEDIA_FILE"
    chmod 600 "$MEDIA_FILE" 2>/dev/null || true
else
    echo "AVISO: el contenedor web no está en ejecución; se omite el respaldo de media."
    MEDIA_FILE=""
fi

echo "==> Eliminando respaldos con más de ${RETENTION_DAYS} días..."
find "$BACKUP_DIR" -maxdepth 1 -type f \( -name 'db_*.sql.gz' -o -name 'media_*.tar.gz' \) -mtime "+${RETENTION_DAYS}" -delete

echo "==> Respaldo completado:"
ls -lh "$DB_FILE" ${MEDIA_FILE:+"$MEDIA_FILE"}
echo "    Recuerda copiar estos archivos fuera del servidor (S3, rsync, etc.)."
