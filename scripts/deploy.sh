#!/usr/bin/env bash
# =============================================================================
# DEPLOY - Despliegue de VentoSur en producción (VPS con Docker)
# =============================================================================
# Uso:
#   bash scripts/deploy.sh            # construye y levanta con el código actual
#   bash scripts/deploy.sh --pull     # además hace git pull --ff-only
#
# Requisitos:
#   - .env.prod configurado en la raíz del proyecto.
#   - Certificados SSL emitidos (bash scripts/init-ssl.sh).
#
# El entrypoint del contenedor web aplica migraciones, recolecta estáticos y
# arranca Gunicorn. Este script solo construye, levanta y verifica /health/.
# =============================================================================
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${ENV_FILE:-$ROOT_DIR/.env.prod}"
COMPOSE=(docker compose -f "$ROOT_DIR/docker/docker-compose.prod.yml" --env-file "$ENV_FILE")
PULL=false

for arg in "$@"; do
    case "$arg" in
        --pull) PULL=true ;;
        -h|--help)
            echo "Uso: bash scripts/deploy.sh [--pull]"
            exit 0
            ;;
        *)
            echo "Opción desconocida: $arg" >&2
            exit 1
            ;;
    esac
done

env_get() {
    local key="$1" default="${2:-}"
    local value
    value="$(grep -E "^${key}=" "$ENV_FILE" | tail -n 1 | cut -d= -f2- | tr -d '\r' || true)"
    value="${value%\"}"; value="${value#\"}"
    value="${value%\'}"; value="${value#\'}"
    printf '%s' "${value:-$default}"
}

if ! command -v docker >/dev/null 2>&1; then
    echo "ERROR: Docker no está instalado." >&2
    exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
    echo "ERROR: el plugin 'docker compose' no está disponible." >&2
    exit 1
fi
if ! docker info >/dev/null 2>&1; then
    echo "ERROR: el daemon de Docker no está en ejecución o el usuario no tiene permisos." >&2
    exit 1
fi
if [[ ! -f "$ENV_FILE" ]]; then
    echo "ERROR: no se encontró $ENV_FILE. Copia .env.production.example y completa los valores." >&2
    exit 1
fi

DOMAIN="$(env_get DOMAIN ventosur.com)"
if [[ ! -f "$ROOT_DIR/docker/letsencrypt/live/$DOMAIN/fullchain.pem" ]]; then
    echo "ERROR: no hay certificado SSL para $DOMAIN. Ejecuta primero: bash scripts/init-ssl.sh" >&2
    exit 1
fi

cd "$ROOT_DIR"

if [[ "$PULL" == true ]]; then
    echo "==> Actualizando código (git pull --ff-only)..."
    git pull --ff-only
fi

echo "==> Construyendo imagen de producción..."
"${COMPOSE[@]}" build web

echo "==> Levantando/recreando servicios..."
"${COMPOSE[@]}" up -d --remove-orphans

echo "==> Esperando a que la aplicación esté sana..."
HEALTHY=false
for _ in $(seq 1 40); do
    # El Host debe estar en ALLOWED_HOSTS (se usa DOMAIN o el primer host).
    # La cabecera X-Forwarded-Proto simula la terminación TLS de Nginx para
    # evitar el redirect HTTPS dentro del propio contenedor.
    if curl -fsS -H "X-Forwarded-Proto: https" -H "Host: ${DOMAIN}" http://127.0.0.1:8000/health/ >/dev/null 2>&1; then
        HEALTHY=true
        break
    fi
    sleep 3
done

if [[ "$HEALTHY" != true ]]; then
    echo "ERROR: la aplicación no respondió al health check. Últimos logs:" >&2
    "${COMPOSE[@]}" logs --tail=80 web >&2 || true
    exit 1
fi

echo "==> Despliegue completado correctamente."
"${COMPOSE[@]}" ps
echo "    URL: https://${DOMAIN}/"
