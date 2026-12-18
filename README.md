# VentoSur — Sistema de Gestión de Transporte Interprovincial

Aplicación web desarrollada con **Django 4.2** para administrar una empresa de
transporte terrestre: agencias, rutas, buses, conductores y salidas, venta y
reserva de pasajes con croquis de asientos, **venta online pública de pasajes**
con código y QR, **pago en línea con Mercado Pago**, **boleto digital PDF con QR
y verificación/abordaje para staff**, encomiendas con seguimiento público,
cierre de caja y reportes (Excel/PDF).

> Proyecto listo para desarrollo local y para desplegar en un VPS Linux con
> Docker + Nginx + PostgreSQL + Redis y SSL gratuito (Let's Encrypt).

---

## Tabla de contenido

- [Funcionalidades](#funcionalidades)
- [Stack tecnológico](#stack-tecnológico)
- [Inicio rápido (local)](#inicio-rápido-local)
- [Inicio rápido (Docker)](#inicio-rápido-docker)
- [Variables de entorno](#variables-de-entorno)
- [Testing y calidad](#testing-y-calidad)
- [Estructura del proyecto](#estructura-del-proyecto)
- [Despliegue en producción](#despliegue-en-producción)
- [Seguridad](#seguridad)
- [Documentación adicional](#documentación-adicional)

---

## Funcionalidades

| Módulo | Descripción |
|---|---|
| **Flota** | CRUD completo de agencias, rutas, buses (genera croquis de asientos automáticamente), conductores y salidas programadas. Eliminación lógica y protección de registros relacionados. |
| **Pasajes** | Croquis interactivo por salida, venta y reserva de asientos (límite de 30 min), confirmación de reservas, liberación automática de reservas vencidas, anulación y postergación a otra salida (solo hasta 2 h antes y sin abordaje registrado), manifiesto de pasajeros imprimible con columna de abordaje. Distingue canal **Taquilla** / **Web** y permite filtrar boletos por canal. |
| **Venta online** | Landing pública (`/online/`) con buscador por origen, destino y fecha, croquis de asientos por salida, registro de datos del pasajero, reserva con expiración configurable, **código único** (`VS-XXXXXXXX`), **QR SVG** y ticket imprimible. Consulta pública por código con datos personales enmascarados. Sin login; protegida con CSRF, honeypot, límite por IP y rate limiting en Nginx. |
| **Pagos online** | Pago de la reserva web con **Mercado Pago Checkout Pro** (preferencias, retorno y webhook firmado con verificación servidor-a-servidor) o con pasarela **simulada** en desarrollo/tests. El monto se toma siempre del pasaje; el pago aprobado confirma el boleto (`VENDIDO`) y limpia la expiración. Si la reserva venció o ya se vendió, el pago queda **reembolso pendiente** y se audita. Procesamiento **idempotente** y bloqueo por fila. Puede deshabilitarse con `PAGOS_PROVIDER=ninguno` (pago solo en taquilla). |
| **Ticket QR y abordaje** | **Boleto digital descargable en PDF con QR** (solo pasajes web `VENDIDO`; DNI enmascarado, ruta, asiento, bus, hora, estado de pago y notas). El QR conserva la URL pública de verificación. Pantalla staff **Verificar / Abordaje** (`/pasajes/abordaje/`) con búsqueda por código, URL del QR escaneada o DNI, registro atómico e idempotente del abordaje, bloqueo de boletos no válidos y **reversión solo para `ADMIN`/`JEFE`**; todo auditado (`ABORDAJE` / `REVERTIR_ABORDAJE`). |
| **Encomiendas** | Registro con tarifa automática (base + peso × tarifa/kg), código de guía único (`ENC-AAAA-NNNN`), avance de estados (Recibida → En tránsito → En destino → Entregada), baja lógica y **seguimiento público** por código sin iniciar sesión. |
| **Finanzas** | Cierre de caja diario por usuario/agencia, panel con indicadores, reportes por rango de fechas con exportación a **Excel** y **PDF**, y alertas internas. |
| **Usuarios** | Usuario personalizado con roles (`ADMIN`, `JEFE`, `BOLETERO`, `ENCOMIENDAS`), agencia y DNI; CRUD de usuarios (solo ADMIN), perfil propio y cambio de contraseña. |
| **Administración** | Panel de Django Admin con todos los modelos registrados y personalizados (listados, filtros, búsqueda, edición en línea). |
| **Auditoría** | Registro persistente e inmutable de acciones sensibles (logins/logouts/fallos, ventas, reservas, confirmaciones, anulaciones, postergaciones, cierres de caja, cambios de usuarios, flota, precios, encomiendas y exportaciones). Pantalla `/auditoria/` con filtros y exportación CSV, solo para `ADMIN`. |
| **Operaciones** | Health checks (`/health/`, `/health/ready/`, `/health/live/`), logging estructurado JSON, Sentry opcional, rate limiting en Nginx, HTTPS/HSTS/cookies seguras. |

### Roles y permisos

| Rol | Acceso |
|---|---|
| `ADMIN` | Todo el sistema: usuarios (incluido eliminar), flota completa (incluido eliminar), pasajes, abordaje (registrar y revertir), encomiendas, finanzas, reportes y auditoría (consulta y exportación CSV). |
| `JEFE` | Dashboard, usuarios de su agencia (ver/crear/editar/activar, sin eliminar ni tocar ADMIN), flota (ver/crear/editar/activar; eliminar solo ADMIN), pasajes, abordaje (registrar y revertir), encomiendas, cierre de caja y reportes. |
| `BOLETERO` | Venta/reserva/anulación/postergación de pasajes, verificación y **registro de abordaje** (sin reversión), manifiesto, cierre de caja y su perfil. |
| `ENCOMIENDAS` | Registro, avance de estados y baja de encomiendas, cierre de caja y su perfil. |
| Público | `/` (redirige a la tienda pública `/online/`), `/online/` (búsqueda, reserva y consulta de pasajes), `/seguimiento/` (consulta de encomiendas) y `/health/`, todo sin login. El **login** (`/login/`) es solo para personal y el **panel interno** está en `/panel/`. |

> El detalle exacto de permisos por vista está en `usuarios/decorators.py`, en
> los decoradores `@rol_requerido(...)` de cada vista y en
> [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md#5-permisos-y-seguridad-de-acceso).

---

## Stack tecnológico

- **Backend:** Python 3.12, Django 4.2 LTS
- **Base de datos:** PostgreSQL 16 (producción) / SQLite (desarrollo y tests)
- **Cache y sesiones:** Redis 7 + `django-redis`
- **Servidor de aplicación:** Gunicorn (WSGI)
- **Servidor web / proxy inverso:** Nginx (TLS, rate limiting, estáticos, CSP)
- **Estáticos:** WhiteNoise + `CompressedManifestStaticFilesStorage`
- **Frontend:** plantillas Django + Bootstrap 5.3.3 y Bootstrap Icons 1.11.3 (CDN jsDelivr)
- **Reportes:** openpyxl (Excel), xhtml2pdf (PDF)
- **Venta online:** `qrcode` (QR en SVG y PNG) y ReportLab (boleto digital en PDF con QR incrustado)
- **Pagos online:** Mercado Pago Checkout Pro vía API REST con `urllib` (sin SDK ni dependencias nuevas)
- **Calidad:** pytest + pytest-django + pytest-cov, Ruff, pre-commit, Bandit
- **Contenedores:** Docker multi-stage + Docker Compose (dev y prod)

---

## Inicio rápido (local)

Requisitos: **Python 3.11 o 3.12** (Django 4.2 no soporta versiones más nuevas).

```bash
# 1. Clonar y entrar al proyecto
git clone https://github.com/alejocalla89-a11y/VENTOSUR-Propuesta-de-Sistema-Web.git
cd VENTOSUR-Propuesta-de-Sistema-Web

# 2. Crear entorno virtual e instalar dependencias
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1

pip install -r requirements-dev.txt

# 3. Configurar variables de entorno de desarrollo
cp .env.example .env        # En Windows: copy .env.example .env

# 4. Migrar, cargar datos de demostración y arrancar
python manage.py migrate
python seed.py
python manage.py runserver
```

Abre <http://127.0.0.1:8000/>: la raíz te lleva a la **tienda pública** (`/online/`) sin pedir login. El **panel interno** del personal está en <http://127.0.0.1:8000/panel/> y el **login de personal** en <http://127.0.0.1:8000/login/>; los usuarios de demostración se listan abajo.

### Usuarios de demostración (`python seed.py`)

| Usuario | Rol | Contraseña |
|---|---|---|
| `admin` | ADMIN (también accede al Django Admin en `/admin/`) | `123456` |
| `jefe_juliaca` | JEFE | `123456` |
| `boletero1` | BOLETERO | `123456` |
| `encomiendas1` | ENCOMIENDAS | `123456` |

> `seed.py` es idempotente y crea datos ficticios coherentes (agencias, rutas,
> buses con asientos, conductores, salidas, pasajes, encomiendas y alertas).
> **No lo ejecutes en producción real** (contraseñas débiles y conocidas).

---

## Inicio rápido (Docker)

Requisitos: Docker Desktop / Docker Engine con el plugin `docker compose`.

```bash
# Desarrollo: web (runserver) + PostgreSQL + Redis, con recarga automática
docker compose -f docker/docker-compose.yml up -d --build

# Ver logs / estado
docker compose -f docker/docker-compose.yml logs -f web
docker compose -f docker/docker-compose.yml ps

# Ejecutar tests dentro del contenedor
docker compose -f docker/docker-compose.yml exec web pytest

# Detener (los datos quedan en volúmenes)
docker compose -f docker/docker-compose.yml down
```

- App: <http://localhost:8000/>
- La base de datos, migraciones, `collectstatic` y `seed.py` se ejecutan
  automáticamente al arrancar el contenedor `web` (entrypoint).
- Nginx opcional en desarrollo: `docker compose -f docker/docker-compose.yml --profile with-nginx up -d` (puerto `8080`).

---

## Variables de entorno

Se cargan automáticamente desde `.env` (y `.env.<entorno>`) gracias a
`python-dotenv`, o desde el entorno del contenedor en producción.

| Variable | Descripción | Ejemplo |
|---|---|---|
| `DJANGO_ENV` | Entorno: `development`, `testing`, `staging`, `production` | `production` |
| `DJANGO_SECRET_KEY` | Clave secreta de Django (**obligatoria en producción**) | cadena aleatoria de 50+ caracteres |
| `DJANGO_DEBUG` | Debug (solo `True` en desarrollo) | `False` |
| `ALLOWED_HOSTS` | Hosts permitidos, separados por coma | `ventosur.com,www.ventosur.com` |
| `ADMIN_URL` | Ruta del Django Admin | `panel-secreto/` |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | PostgreSQL (producción) | `ventosur` |
| `DB_ENGINE` | Motor de BD en desarrollo para usar PostgreSQL en Docker | `django.db.backends.postgresql` |
| `REDIS_URL` | URL de Redis (cache/sesiones en producción) | `redis://:pass@redis:6379/1` |
| `CACHE_BACKEND` | Backend de cache en desarrollo | `django.core.cache.backends.redis.RedisCache` |
| `EMAIL_HOST*`, `EMAIL_PORT`, `DEFAULT_FROM_EMAIL` | SMTP opcional (si faltan credenciales, los correos van a consola) | `smtp.sendgrid.net` |
| `CSRF_TRUSTED_ORIGINS` | Orígenes extra de confianza para CSRF | `https://ventosur.com` |
| `SENTRY_DSN` | DSN de Sentry (opcional) | `https://...` |
| `APP_VERSION` | Versión mostrada en el footer y `/health/` | `1.0.0` |
| `RESERVA_PASAJE_MINUTOS` | Minutos que una reserva mantiene el asiento antes de liberarlo | `30` |
| `VENTA_ONLINE_MINUTOS_ANTELACION` | Antelación mínima para reservar en línea una salida | `30` |
| `VENTA_ONLINE_MAX_RESERVAS_POR_HORA` | Máximo de intentos de reserva por IP y hora en Django (`0` desactiva) | `10` |
| `PAGOS_PROVIDER` | Pasarela de pago: `simulado` (dev/tests), `mercadopago` o `ninguno` (solo taquilla). En producción se prohíbe `simulado` | `mercadopago` |
| `PAGOS_MONEDA` | Moneda ISO 4217 de los pagos | `PEN` |
| `MERCADOPAGO_ACCESS_TOKEN` | Access token de Mercado Pago (obligatorio si `PAGOS_PROVIDER=mercadopago`) | `APP-...` |
| `MERCADOPAGO_WEBHOOK_SECRET` | Secreto de firma del webhook de Mercado Pago (obligatorio si `PAGOS_PROVIDER=mercadopago`) | cadena aleatoria |
| `MERCADOPAGO_TIMEOUT` | Timeout en segundos para llamadas a la API de Mercado Pago | `15` |

Plantillas:
- Desarrollo: [`.env.example`](.env.example)
- Producción: [`.env.production.example`](.env.production.example)

---

## Testing y calidad

```bash
pytest                                  # suite completa (usa config.settings.testing)
pytest --cov --cov-report=term-missing  # con cobertura
ruff check .                            # linter
ruff format --check .                   # formato
python manage.py check                  # chequeo del sistema
python manage.py check --deploy         # chequeo de configuración de producción
```

La suite (`tests/`) cubre modelos (restricciones de integridad, tarifas,
estados), vistas y flujos de negocio (login/permisos, CRUD, venta/reserva de
pasajes, postergación, encomiendas, cierre de caja, exportes Excel/PDF, health
checks), **venta online** (búsqueda, croquis, reserva, expiración, código/QR,
consulta, rate limit, CSRF, honeypot, concurrencia e integración con taquilla),
**pagos online** (proveedor simulado, Mercado Pago con mocks, webhook firmado,
conciliación de retorno, idempotencia, montos manipulados, vencimientos,
reembolsos y validación fail-fast de producción), **ticket QR y abordaje** (PDF
con QR, descarga solo de boletos web `VENDIDO`, enlaces en confirmación/ticket,
permisos por rol, búsqueda por código/URL del QR/DNI, registro idempotente,
bloqueo de estados inválidos, reversión solo `ADMIN`/`JEFE`, auditoría y
manifiesto) y auditoría (registro por flujo, permisos, filtros, CSV,
inmutabilidad y admin de solo lectura). En CI se ejecuta con `DJANGO_ENV=testing`
sobre SQLite en memoria.

Pre-commit (opcional):

```bash
pre-commit install
pre-commit run --all-files
```

---

## Estructura del proyecto

```text
.
├── config/                     # Proyecto Django
│   ├── settings/               # Settings por entorno (base, development, production, staging, testing)
│   ├── management/commands/    # wait_for_db
│   ├── urls.py, views.py       # Rutas raíz y vistas de error
│   ├── health_urls.py / health_views.py
│   ├── middleware.py           # Correlation ID, logging de requests, headers de seguridad, auditoría de auth
│   └── context_processors.py   # APP_VERSION, APP_ENVIRONMENT, rol, etc.
├── usuarios/                   # Usuario personalizado, roles, CRUD, perfil, helpers/constantes de permisos
├── flota/                      # Agencias, rutas, buses, asientos, conductores, salidas y templates/
├── pasajes/                    # Pasajes, croquis, manifiesto, abordaje QR, services.py y templates/
├── venta_online/               # Landing pública, búsqueda, croquis, reserva, QR/PDF del boleto y templates/
├── pagos/                      # Pagos online: Pago, proveedores (Mercado Pago/simulado), webhook, checkout y templates/
├── encomiendas/                # Encomiendas, seguimiento público, services.py y templates/
├── finanzas/                   # Cierre de caja, alertas, reportes Excel/PDF, services.py y templates/
├── auditoria/                  # AuditLog inmutable, señales auth, vista solo ADMIN, CSV y templates/
├── templates/                  # Plantillas globales (base, base_public, dashboard, login, seguimiento, errors/)
├── static/css/                 # CSS modular (base.css, public.css, public-animations.css, login.css)
├── tests/                      # Suite pytest (modelos, vistas, integración)
├── docker/                     # Dockerfile, compose dev/prod, nginx, backups, init-db
├── scripts/                    # init-ssl.sh, deploy.sh, renew-ssl.sh, backup.sh, restore.sh
├── docs/                       # DEPLOYMENT.md, ARCHITECTURE.md, SECURITY.md y poster/ (póster UNAJ)
├── .agent/rules/               # Reglas locales con convenciones del proyecto
├── seed.py                     # Datos de demostración idempotentes
├── requirements.txt            # Dependencias de producción
├── requirements-dev.txt        # Dependencias de desarrollo/tests
├── Makefile                    # Atajos de desarrollo y operación
├── ruff.toml, pytest.ini, .pre-commit-config.yaml
└── .github/workflows/ci.yml    # CI/CD (lint, tests, seguridad, docker, deploy)
```

---

## Despliegue en producción

Guía completa paso a paso en **[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md)**.
Resumen del flujo en un VPS Linux (Ubuntu 22.04/24.04) con Docker:

```bash
# 1. Clonar y configurar
sudo mkdir -p /opt/ventosur && sudo chown $USER /opt/ventosur
git clone https://github.com/alejocalla89-a11y/VENTOSUR-Propuesta-de-Sistema-Web.git /opt/ventosur
cd /opt/ventosur
cp .env.production.example .env.prod
nano .env.prod                      # dominio, secretos, contraseñas, email

# 2. Emitir el primer certificado SSL (DNS del dominio/www apuntando al VPS)
bash scripts/init-ssl.sh

# 3. Construir, migrar y levantar el stack
bash scripts/deploy.sh

# 4. (Recomendado) cron para renovación SSL y respaldos diarios
crontab -e
# 15 3 * * * cd /opt/ventosur && bash scripts/renew-ssl.sh >> logs/ssl-renew.log 2>&1
# 30 2 * * * cd /opt/ventosur && bash scripts/backup.sh >> logs/backup.log 2>&1
```

El entrypoint del contenedor `web` espera a la base de datos, aplica
migraciones, recolecta estáticos y arranca Gunicorn detrás de Nginx (HTTPS).
Los respaldos se guardan en `docker/backups/`.

---

## Seguridad

Resumen (detalle en **[`docs/SECURITY.md`](docs/SECURITY.md)**):

- Settings de producción que **fallan al arrancar** si faltan `DJANGO_SECRET_KEY`,
  `DB_PASSWORD` o `ALLOWED_HOSTS` (sin valores inseguros por defecto).
- HTTPS obligatorio con redirección, HSTS, cookies `Secure`/`HttpOnly`,
  `SECURE_PROXY_SSL_HEADER` para el proxy Nginx, CSRF protegido.
- Cabeceras de seguridad en Nginx y middleware (CSP, X-Frame-Options `DENY`,
  `nosniff`, Referrer-Policy, Permissions-Policy).
- Rate limiting en Nginx para `/login/`, `/admin/`, `/online/` y `/online/salidas/<id>/reservar/`.
- Protección de sobreventa a nivel de base de datos (restricción única parcial
  de pasajes activos por salida/asiento).
- Sin credenciales por defecto: los usuarios demo solo se crean ejecutando
  `seed.py` explícitamente.
- Contenedor de aplicación ejecutado como usuario **no root** (`appuser`).
- CSRF con `CSRF_TRUSTED_ORIGINS` configurable; `SECRET_KEY` y credenciales
  solo en variables de entorno/`.env.prod` (nunca en el repositorio).
- Logging de eventos de seguridad (`django.security`, logins fallidos) y
  opción de Sentry.
- Auditoría persistente e inmutable (`AuditLog`): registra accesos y operaciones
  de negocio con usuario, IP y User-Agent; consulta y exportación CSV solo para
  `ADMIN`; visible en Django Admin en modo solo lectura.
- Venta online pública sin login con CSRF, honeypot antispam, límite de intentos
  por IP en Django y rate limiting específico en Nginx; los datos personales se
  enmascaran en la consulta pública y el asiento se protege con la restricción
  única de BD y expiración automática.
- Pagos online con **verificación de firma HMAC** en el webhook, consulta
  servidor-a-servidor del estado real, monto/moneda comparados contra el pago
  guardado, procesamiento idempotente con bloqueo por fila, prohibición del
  proveedor simulado en producción y CSP `form-action` limitado a la pasarela.
- Ticket QR y abordaje: el PDF solo se genera para pasajes `WEB` en estado
  `VENDIDO` y mantiene el DNI enmascarado; la verificación y el registro de
  abordaje exigen rol `ADMIN`/`JEFE`/`BOLETERO`, se ejecutan con bloqueo por fila
  (sin dobles abordajes), la reversión queda restringida a `ADMIN`/`JEFE` y todo
  movimiento se registra en auditoría (`ABORDAJE` / `REVERTIR_ABORDAJE`). El
  QR nunca contiene datos personales: apunta a la URL pública de verificación.
- Separación de layouts y accesos: las páginas públicas de compra y seguimiento
  usan `base_public.html` (solo menú de pasajero: Comprar Pasajes, Consultar mi
  reserva y Rastrear Encomienda); no muestran ningún enlace de acceso al
  personal ni Reportes, Usuarios, Auditoría, Flota o Cierre de Caja, ni siquiera
  con una sesión de staff abierta. La raíz `/` lleva a la tienda pública sin
  login; el panel interno está en `/panel/` (protegido) y el login exclusivo de
  personal en `/login/`, que el personal conoce por URL directa.
- CI ejecuta Ruff, tests, Bandit, `pip-audit` y `manage.py check --deploy`.

> Genera secretos robustos:
> `python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"`

---

## Documentación adicional

- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) — despliegue paso a paso en VPS,
  SSL, backups, restauración, actualizaciones, operación y solución de problemas.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — arquitectura, modelos de
  datos, flujos principales, permisos, configuración y decisiones de diseño.
- [`docs/SECURITY.md`](docs/SECURITY.md) — modelo de seguridad, checklist de
  producción, gestión de secretos, respuesta ante incidentes.

---

## Licencia

Uso privado / académico. Proyecto de gestión de transporte — VentoSur.
