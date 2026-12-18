#!/usr/bin/env bash
# =============================================================================
# INIT-SSL - Emite el primer certificado Let's Encrypt (VentoSur)
# =============================================================================
# Requisitos:
#   - Dominio (y www) apuntando por DNS a este servidor.
#   - Puerto 80 accesible desde Internet.
#   - .env.prod con DOMAIN y CERTBOT_EMAIL.
#
# Uso:
#   bash scripts/init-ssl.sh
#
# Qué hace:
#   1. Levanta un Nginx temporal que solo responde al challenge ACME.
#   2. Solicita el certificado con Certbot (webroot).
#   3. Detiene el Nginx temporal. El stack de producción ya puede arrancar
#      con HTTPS usando los certificados en docker/letsencrypt/.
# =============================================================================
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${ENV_FILE:-$ROOT_DIR/.env.prod}"
COMPOSE=(docker compose -f "$ROOT_DIR/docker/docker-compose.prod.yml" --env-file "$ENV_FILE")
BOOTSTRAP_NAME="ventosur_acme_bootstrap"

env_get() {
    local key="$1" default="${2:-}"
    local value
    value="$(grep -E "^${key}=" "$ENV_FILE" | tail -n 1 | cut -d= -f2- | tr -d '\r' || true)"
    value="${value%\"}"; value="${value#\"}"
    value="${value%\'}"; value="${value#\'}"
    printf '%s' "${value:-$default}"
}

if [[ ! -f "$ENV_FILE" ]]; then
    echo "ERROR: no se encontró $ENV_FILE (copia .env.production.example y complétalo)." >&2
    exit 1
fi

DOMAIN="$(env_get DOMAIN)"
CERTBOT_EMAIL="$(env_get CERTBOT_EMAIL)"
WWW_DOMAIN="${WWW_DOMAIN:-www.${DOMAIN}}"

if [[ -z "$DOMAIN" || -z "$CERTBOT_EMAIL" ]]; then
    echo "ERROR: DOMAIN y CERTBOT_EMAIL son obligatorios en $ENV_FILE" >&2
    exit 1
fi

CERT_PATH="$ROOT_DIR/docker/letsencrypt/live/$DOMAIN/fullchain.pem"
if [[ -f "$CERT_PATH" ]]; then
    echo "Ya existe un certificado para $DOMAIN en $CERT_PATH. Nada que hacer."
    exit 0
fi

mkdir -p "$ROOT_DIR/docker/certbot-webroot" "$ROOT_DIR/docker/letsencrypt"

if docker ps --format '{{.Names}}' | grep -qx "$BOOTSTRAP_NAME"; then
    docker rm -f "$BOOTSTRAP_NAME" >/dev/null
fi

cleanup() {
    docker rm -f "$BOOTSTRAP_NAME" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "==> Levantando Nginx temporal para el challenge ACME..."
docker run --rm -d --name "$BOOTSTRAP_NAME" \
    -p 80:80 \
    -v "$ROOT_DIR/docker/certbot-webroot:/var/www/certbot:ro" \
    -v "$ROOT_DIR/docker/nginx/bootstrap.conf:/etc/nginx/conf.d/default.conf:ro" \
    nginx:1.27-alpine >/dev/null

sleep 2

echo "==> Solicitando certificado para $DOMAIN y $WWW_DOMAIN..."
if ! "${COMPOSE[@]}" --profile ssl run --rm certbot certonly \
    --webroot -w /var/www/certbot \
    -d "$DOMAIN" -d "$WWW_DOMAIN" \
    --email "$CERTBOT_EMAIL" \
    --agree-tos --no-eff-email --non-interactive; then
    echo "AVISO: falló la solicitud con www.$DOMAIN; reintentando solo con $DOMAIN..."
    "${COMPOSE[@]}" --profile ssl run --rm certbot certonly \
        --webroot -w /var/www/certbot \
        -d "$DOMAIN" \
        --email "$CERTBOT_EMAIL" \
        --agree-tos --no-eff-email --non-interactive
fi

cleanup
trap - EXIT

if [[ ! -f "$CERT_PATH" ]]; then
    echo "ERROR: el certificado no se generó. Revisa DNS, puerto 80 y los logs de Certbot." >&2
    exit 1
fi

echo "Certificado emitido correctamente en docker/letsencrypt/live/$DOMAIN/"
echo "Siguiente paso: bash scripts/deploy.sh"
