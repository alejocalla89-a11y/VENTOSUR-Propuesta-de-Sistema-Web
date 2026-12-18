# =============================================================================
# DOCKERFILE - VentoSur (Multi-stage build para imagen ligera)
# =============================================================================
# Build producción:
#   docker build -t ventosur:latest -f docker/Dockerfile .
# Build desarrollo (incluye dependencias de test):
#   docker build --build-arg INSTALL_DEV=true -t ventosur:dev -f docker/Dockerfile .
# =============================================================================

# ---- STAGE 1: Builder ----
FROM python:3.12-slim AS builder

ARG INSTALL_DEV=false

# Variables de entorno para build
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Instalar dependencias del sistema para compilar paquetes
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Directorio de trabajo
WORKDIR /app

# Copiar requirements primero (cache layer)
COPY requirements.txt requirements-dev.txt ./

# Instalar dependencias en un entorno virtual
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
RUN pip install --upgrade pip setuptools wheel && \
    pip install -r requirements.txt && \
    if [ "$INSTALL_DEV" = "true" ]; then pip install -r requirements-dev.txt; fi

# ---- STAGE 2: Production ----
FROM python:3.12-slim AS production

# Variables de entorno
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    DJANGO_ENV=production \
    APP_VERSION=1.0.0

# Instalar dependencias runtime mínimas
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Crear usuario no-root
RUN groupadd -r appuser && useradd -r -g appuser appuser

# Copiar venv del builder
COPY --from=builder /opt/venv /opt/venv

# Directorio de trabajo
WORKDIR /app

# Copiar código de la aplicación
COPY --chown=appuser:appuser . .

# Dar permisos de ejecución al entrypoint y preparar directorios
RUN chmod +x /app/docker/entrypoint.sh && \
    mkdir -p /app/staticfiles /app/media /app/logs /app/emails && \
    chown -R appuser:appuser /app/staticfiles /app/media /app/logs /app/emails

# Cambiar a usuario no-root
USER appuser

# Recopilar archivos estáticos en tiempo de build.
# Los settings de producción validan variables obligatorias al importarse; se
# pasan valores ficticios SOLO para este paso de build (no quedan en la imagen
# porque van en línea y no con ENV).
RUN DJANGO_SECRET_KEY=build-only-secret-key \
    DB_PASSWORD=build-only-db-password \
    ALLOWED_HOSTS=localhost \
    python manage.py collectstatic --noinput --clear

# Health check: usa un Host válido (DOMAIN o el primer ALLOWED_HOSTS) y simula
# la terminación TLS de Nginx para evitar el redirect HTTPS interno.
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD sh -c 'H="${DOMAIN:-$(printf "%s" "${ALLOWED_HOSTS:-localhost}" | cut -d, -f1 | tr -d " \r")}"; curl -fsS -H "X-Forwarded-Proto: https" -H "Host: $H" http://localhost:8000/health/ || exit 1'

# Exponer puerto
EXPOSE 8000

# Entrypoint: espera BD, migra, collectstatic y ejecuta el CMD.
# Se invoca con /bin/sh para no depender del bit de ejecución en bind mounts.
ENTRYPOINT ["/bin/sh", "/app/docker/entrypoint.sh"]

# Comando por defecto (sobrescribir en docker-compose)
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "60", "--access-logfile", "-", "--error-logfile", "-"]
