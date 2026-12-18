#!/usr/bin/env bash
# =============================================================================
# RENEW-SSL - Renueva certificados Let's Encrypt y recarga Nginx
# =============================================================================
# Uso:
#   bash scripts/renew-ssl.sh
#
# Cron sugerido (diario 03:15). Certbot solo renueva si faltan < 30 días:
#   15 3 * * * cd /opt/ventosur && bash scripts/renew-ssl.sh >> logs/ssl-renew.log 2>&1
# =============================================================================
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${ENV_FILE:-$ROOT_DIR/.env.prod}"
COMPOSE=(docker compose -f "$ROOT_DIR/docker/docker-compose.prod.yml" --env-file "$ENV_FILE")
FLAG_HOST="$ROOT_DIR/docker/letsencrypt/.renewed"

if [[ ! -f "$ENV_FILE" ]]; then
    echo "ERROR: no se encontró $ENV_FILE" >&2
    exit 1
fi

rm -f "$FLAG_HOST"

echo "==> Comprobando renovación de certificados..."
"${COMPOSE[@]}" --profile ssl run --rm certbot renew \
    --webroot -w /var/www/certbot \
    --quiet \
    --deploy-hook "touch /etc/letsencrypt/.renewed"

if [[ -f "$FLAG_HOST" ]]; then
    echo "==> Certificado renovado. Recargando Nginx..."
    "${COMPOSE[@]}" exec -T nginx nginx -s reload
    rm -f "$FLAG_HOST"
    echo "==> Nginx recargado con los nuevos certificados."
else
    echo "==> No hay certificados próximos a vencer. Nada que hacer."
fi
