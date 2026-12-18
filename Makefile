# =============================================================================
# VENTOSUR - Makefile (atajos de desarrollo y producción)
# =============================================================================
# Uso: make <comando>
# =============================================================================
.DEFAULT_GOAL := help
.PHONY: help install migrate seed run test coverage lint format check \
        check-deploy docker-build docker-up docker-down docker-logs docker-test \
        prod-up prod-down prod-logs prod-migrate backup ssl-init ssl-renew clean collectstatic

PYTHON ?= python
PIP ?= pip
COMPOSE_DEV = docker compose -f docker/docker-compose.yml
COMPOSE_PROD = docker compose -f docker/docker-compose.prod.yml --env-file .env.prod

help: ## Muestra esta ayuda
	@echo "VentoSur - Comandos disponibles:"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

# -----------------------------------------------------------------------------
# Desarrollo local
# -----------------------------------------------------------------------------
install: ## Instala dependencias (prod + dev)
	$(PIP) install -r requirements.txt -r requirements-dev.txt

migrate: ## Aplica migraciones
	$(PYTHON) manage.py migrate

seed: ## Carga datos ficticios
	$(PYTHON) seed.py

run: ## Inicia servidor de desarrollo
	$(PYTHON) manage.py runserver

collectstatic: ## Recolecta archivos estáticos
	$(PYTHON) manage.py collectstatic --noinput

# -----------------------------------------------------------------------------
# Calidad y tests
# -----------------------------------------------------------------------------
test: ## Ejecuta tests
	DJANGO_ENV=testing pytest

coverage: ## Ejecuta tests con cobertura y reporte HTML
	DJANGO_ENV=testing pytest --cov=. --cov-report=term-missing --cov-report=html

lint: ## Verifica estilo y errores con Ruff
	ruff check .

format: ## Formatea el código con Ruff
	ruff format .
	ruff check . --fix

check: ## Verifica configuración de Django (testing)
	DJANGO_ENV=testing $(PYTHON) manage.py check

check-deploy: ## Verifica configuración de producción (usa valores ficticios si faltan)
	DJANGO_ENV=production \
	DJANGO_SECRET_KEY=$${DJANGO_SECRET_KEY:-check-only-secret-key-0123456789abcdefghijklmnopqrstuvwxyz} \
	DB_PASSWORD=$${DB_PASSWORD:-check-only} \
	ALLOWED_HOSTS=$${ALLOWED_HOSTS:-localhost} \
	$(PYTHON) manage.py check --deploy --fail-level WARNING

# -----------------------------------------------------------------------------
# Docker - Desarrollo
# -----------------------------------------------------------------------------
docker-build: ## Construye imagen Docker (desarrollo)
	$(COMPOSE_DEV) build

docker-up: ## Levanta stack de desarrollo (web + db + redis)
	$(COMPOSE_DEV) up -d --build

docker-down: ## Detiene stack de desarrollo
	$(COMPOSE_DEV) down

docker-logs: ## Muestra logs del stack de desarrollo
	$(COMPOSE_DEV) logs -f web

docker-test: ## Ejecuta tests dentro del contenedor
	$(COMPOSE_DEV) exec web pytest

# -----------------------------------------------------------------------------
# Docker - Producción
# -----------------------------------------------------------------------------
prod-up: ## Despliega en producción (build + up + health check)
	bash scripts/deploy.sh

prod-down: ## Detiene stack de producción
	$(COMPOSE_PROD) down

prod-logs: ## Muestra logs de producción
	$(COMPOSE_PROD) logs -f web

prod-migrate: ## Aplica migraciones en producción
	$(COMPOSE_PROD) exec web python manage.py migrate --noinput

ssl-init: ## Emite el primer certificado SSL (Let's Encrypt)
	bash scripts/init-ssl.sh

ssl-renew: ## Renueva certificados SSL y recarga Nginx
	bash scripts/renew-ssl.sh

# -----------------------------------------------------------------------------
# Mantenimiento
# -----------------------------------------------------------------------------
backup: ## Ejecuta respaldo de base de datos y media
	bash scripts/backup.sh

clean: ## Limpia archivos temporales/caché
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	rm -rf .pytest_cache .ruff_cache htmlcov .coverage coverage.xml
