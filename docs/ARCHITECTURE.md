# Arquitectura del sistema — VentoSur

Documento técnico de referencia: componentes, modelo de datos, flujos de
negocio, permisos y decisiones de diseño.

---

## 1. Vista general

```text
                        ┌──────────────────────────────────────────────┐
  Navegador  ──HTTPS──▶ │  Nginx (TLS, HTTP→HTTPS, rate limit, CSP)    │
  (usuarios/público)    └───────────────┬──────────────────────────────┘
                                        │ proxy HTTP (red Docker interna)
                                        ▼
                        ┌──────────────────────────────────────────────┐
                        │  Gunicorn (gthread) ── Django 4.2            │
                        │  ├─ Middleware (seguridad, logging, auth)    │
                        │  ├─ Vistas por app + plantillas Bootstrap 5  │
                        │  ├─ WhiteNoise (estáticos de respaldo)       │
                        │  └─ Django Admin                             │
                        └───────┬───────────────────────┬──────────────┘
                                │                       │
                                ▼                       ▼
                     ┌────────────────────┐   ┌────────────────────┐
                     │ PostgreSQL 16      │   │ Redis 7            │
                     │ (datos y sesiones) │   │ (cache, sesiones)  │
                     └────────────────────┘   └────────────────────┘
```

- **Un solo proceso de aplicación** (Django monolítico con plantillas del
  lado del servidor). No hay API REST separada ni frontend SPA.
- **Nginx** sirve `/static/` (volumen compartido `static_data` con la app) y
  `/media/`, y hace proxy del resto a `web:8000`.
- **Redis** se usa como cache y backend de sesiones en producción
  (`django-redis`). En desarrollo se usa `LocMemCache` por defecto (o Redis si
  se configura `CACHE_BACKEND`).
- **WhiteNoise** actúa como respaldo de estáticos y añade hashes a los nombres
  de archivo (`CompressedManifestStaticFilesStorage`), permitiendo cache
  inmutable de 1 año.

### Entornos (`DJANGO_ENV`)

`config.settings` es un paquete; `config/settings/__init__.py` carga `.env` (si
existe) y despacha al módulo del entorno:

| `DJANGO_ENV` | Módulo | Base de datos | Cache | Debug |
|---|---|---|---|---|
| `development` (defecto) | `development.py` | SQLite (o PostgreSQL si `DB_ENGINE`) | LocMem (o Redis si `CACHE_BACKEND`) | `True` |
| `testing` | `testing.py` | SQLite `:memory:` | LocMem | `False` |
| `staging` | `staging.py` | PostgreSQL | Redis | `False` |
| `production` | `production.py` | PostgreSQL (obligatoria) | Redis (`django-redis`) | `False` |

`production.py` **valida al importar** que existan `DJANGO_SECRET_KEY`,
`DB_PASSWORD` y `ALLOWED_HOSTS`; si faltan, el proceso no arranca (fallo
seguro). El módulo `testing.py` usa hashers rápidos (MD5) y desactiva
middlewares de logging para acelerar la suite.

---

## 2. Estructura de apps

| App | Responsabilidad | Modelos |
|---|---|---|
| `config` | Settings, URLs raíz, health checks, middleware, context processors, comando `wait_for_db` | — |
| `flota` | Catálogo operativo de transporte | `Agencia`, `Ruta`, `Bus`, `Asiento`, `Conductor`, `Salida` |
| `pasajes` | Venta/reserva/anulación/postergación de pasajes, manifiesto y verificación/registro/reversión de abordaje; servicios de reserva web, códigos, enmascaramiento y abordaje | `Pasaje` |
| `venta_online` | Venta online pública: landing, búsqueda de salidas, croquis, reserva con expiración, QR, boleto digital PDF y consulta | — (usa modelos de `flota`/`pasajes`) |
| `pagos` | Pagos online: intentos de pago, proveedores (`simulado`/`mercadopago`/`ninguno`), checkout, webhook firmado, conciliación de retorno y confirmación idempotente | `Pago` |
| `encomiendas` | Gestión y seguimiento de encomiendas; lógica de negocio en `services.py` | `Encomienda` |
| `finanzas` | Cierre de caja, alertas, métricas y reportes Excel/PDF (`services.py`) | `CierreCaja`, `Alerta` |
| `usuarios` | Usuario personalizado, roles, CRUD, perfil y constantes/helpers de permisos (`decorators.py`) | `Usuario` |
| `auditoria` | Trazabilidad de accesos y operaciones de negocio; consulta y CSV solo ADMIN | `AuditLog` |

### `config` (infraestructura transversal)

- **URLs:** `config/urls.py` monta `/` (redirige a la tienda pública `/online/`),
  `/online/`, `/login/` (acceso exclusivo de personal), `/logout/`, `/panel/`
  (dashboard interno protegido), `/seguimiento/`, `/pasajes/`, `/encomiendas/`,
  `/finanzas/`, `/flota/`, `/usuarios/`, `/auditoria/`, `/health/` y el admin
  en `settings.ADMIN_URL`.
- **Health checks** (`config/health_views.py`):
  - `GET /health/` → verifica BD (`SELECT 1`), cache (escritura/lectura) y
    almacenamiento (escritura en `MEDIA_ROOT`); devuelve JSON con estado
    `healthy|degraded|unhealthy` y código 200/503. También informa de
    migraciones pendientes.
  - `GET /health/ready/` → readiness (BD + cache).
  - `GET /health/live/` → liveness (solo proceso vivo).
- **Middleware** (`config/middleware.py`, orden en `base.py`):
  1. `SecurityMiddleware` (Django)
  2. `WhiteNoiseMiddleware`
  3. `SessionMiddleware`, `CommonMiddleware`, `CsrfViewMiddleware`,
     `AuthenticationMiddleware`, `MessageMiddleware`,
     `XFrameOptionsMiddleware`
  4. `config.middleware.SecurityHeadersMiddleware` → añade
     `X-Content-Type-Options`, `X-Frame-Options`, `X-XSS-Protection`,
     `Referrer-Policy`, `Permissions-Policy`.
  5. `config.middleware.RequestLoggingMiddleware` → asigna
     `X-Correlation-ID`, mide duración y registra request/response; añade
     `X-Response-Time`. Registra eventos de autenticación (login, logout,
     login fallido) vía señales.
- **Logging:** consola + archivos rotativos en `logs/` (`django.log`,
  `errors.log`, `security.log`); en producción formato JSON
  (`python-json-logger`), listo para ELK/Loki. En `testing` se silencia.
- **Context processor** `config.context_processors.app_info`: expone
  `APP_VERSION`, `APP_ENVIRONMENT`, rol, datos de agencia, banderas de permisos
  (`PUEDE_PASAJES`, `PUEDE_ENCOMIENDAS`, `PUEDE_GESTION`, `ES_ADMIN`),
  `PAGOS_ONLINE_DISPONIBLES` y `PAGOS_PROVIDER` a las plantillas.
- **Plantillas y CSS modular:** las plantillas globales viven en `templates/`
  (`base.html`, `base_public.html`, `login.html`, `dashboard.html`,
  `seguimiento.html`, `errors/`) y las de cada módulo en
  `<app>/templates/<app>/`. Los estilos en `static/css/` se dividen en
  `base.css` (compartido/panel interno), `public.css` (identidad del sitio
  público), `public-animations.css` (animaciones y microinteracciones) y
  `login.css` (pantalla de acceso de personal).

---

## 3. Modelo de datos

```text
Usuario (AUTH_USER_MODEL)
  rol: ADMIN | JEFE | BOLETERO | ENCOMIENDAS
  agencia ──▶ Agencia (SET_NULL)
  dni (único, opcional)

Agencia 1──N Ruta (origen)   ──┐
        1──N Ruta (destino)  ──┤  UniqueConstraint(origen, destino)
                                 │  clean(): origen != destino
                                 ▼
Bus 1──N Asiento                 Ruta 1──N Salida N──1 Bus
 (save() genera filas×columnas)        1──N Salida N──1 Conductor
                                        │
                     ┌──────────────────┴───────────────────────┐
                     ▼                                          ▼
            Salida 1──N Pasaje                         Salida 1──N Encomienda
              Pasaje N──1 Asiento                        Encomienda N──1 Ruta
              Pasaje N──1 Usuario (vendedor; nulo en ventas web)             Encomienda N──1 Usuario (encargado)
              Pasaje 1──1 Pasaje (pasaje_anterior, postergación)
              Pasaje.codigo (único, solo reservas web: VS-XXXXXXXX)
              Pasaje.fecha_abordaje + Pasaje.abordado_por ──▶ Usuario (PROTECT)
              Pasaje 1──N Pago (PROTECT; un solo APROBADO por pasaje)

Pago
  proveedor (simulado | mercadopago), referencia única PAGO-XXXXXXXX…
  monto/moneda, estado (PENDIENTE | APROBADO | RECHAZADO | CANCELADO | REEMBOLSO_PENDIENTE)
  metodo, external_id, preference_id, checkout_url, payload (JSON), observacion
  fecha_creacion, fecha_actualizacion, fecha_pago

CierreCaja N──1 Usuario, N──1 Agencia   UniqueConstraint(fecha, usuario, agencia)
Alerta (mensaje, nivel, leida)

AuditLog (append-only)
  usuario ──▶ Usuario (SET_NULL) + usuario_username (copia histórica)
  accion (choices), entidad, entidad_id, descripcion, datos (JSON)
  ip, user_agent, fecha (indexada)
```

### Reglas de integridad y negocio relevantes

| Modelo | Regla | Dónde se garantiza |
|---|---|---|
| `Ruta` | No puede tener mismo origen y destino | `clean()` + `UniqueConstraint(origen, destino)` |
| `Bus` | Al crearse genera `filas × columnas` asientos numerados consecutivamente | `Bus.save()` con `bulk_create` |
| `Asiento` | Único por `(bus, numero)` | `UniqueConstraint` |
| `Conductor` | `dni` y `licencia` únicos | `unique=True` |
| `Salida` | Estados: `PROGRAMADA`, `EN_CURSO`, `FINALIZADA`, `CANCELADA` | choices; cancelación anula pasajes activos |
| `Pasaje` | **No sobreventa**: solo un pasaje activo (`RESERVADO`/`VENDIDO`) por `(salida, asiento)` | `UniqueConstraint` parcial con `condition=Q(estado__in=[...])` en BD |
| `Pasaje` | Reserva asigna `fecha_limite_reserva = now + RESERVA_PASAJE_MINUTOS` (30 por defecto) | `Pasaje.save()` |
| `Pasaje` | Canales `TAQUILLA` (por defecto) y `WEB`; `vendedor` es nulo en ventas web | choices + `vendedor` nullable |
| `Pasaje` | Código público único `VS-XXXXXXXX` (alfabeto sin caracteres ambiguos, generado con `secrets`) | `unique=True` + `generar_codigo_reserva()` |
| `Pasaje` | Anulación/postergación solo hasta 2 h antes de la salida y sin abordaje registrado | `Pasaje.puede_anular_o_postergar` |
| `Pasaje` | Abordaje: solo boleto `VENDIDO`, salida activa `PROGRAMADA`/`EN_CURSO`, sin abordaje previo | `evaluar_abordaje()` + `registrar_abordaje()` con `select_for_update` |
| `Pasaje` | `fecha_abordaje` / `abordado_por` de solo lectura en Django Admin | `readonly_fields` |
| `Pasaje` | Reservas vencidas se liberan (`ANULADO`) automáticamente | vistas de pasajes (barrido al listar/croquis) |
| `Pasaje` | Postergar crea un pasaje nuevo en otra salida y marca el original `POSTERGADO` enlazando `pasaje_anterior` | vista `postergar_pasaje` |
| `Pago` | Referencia interna única `PAGO-<20 hex>` (≈ 80 bits) | `unique=True` + `generar_referencia_pago()` |
| `Pago` | **Un solo pago `APROBADO` por pasaje** | `UniqueConstraint` parcial `condition=Q(estado='APROBADO')` |
| `Pago` | Monto y moneda se fijan desde `Pasaje.precio`/`PAGOS_MONEDA`; el resultado de la pasarela debe coincidir | `iniciar_pago_online()` + `coincide_monto()` en webhook/retorno |
| `Pago` | Procesamiento atómico e idempotente de resultados | `procesar_resultado_pago()` con `select_for_update` |
| `Pago` | Aprobado con reserva vigente → `Pasaje.VENDIDO`; reserva vencida/anulada o pasaje ya vendido → `REEMBOLSO_PENDIENTE` (no se revive la reserva) | `procesar_resultado_pago()` |
| `Encomienda` | Código `ENC-<año>-<secuencial 4 dígitos>` único, generado en `save()` | `Encomienda.save()` |
| `Encomienda` | Monto = `max(peso, 1) × tarifa_kg + tarifa_base` | `Encomienda.calcular_tarifa()` / `save()` |
| `Encomienda` | Estados secuenciales: `RECIBIDA → EN_TRANSITO → EN_DESTINO → ENTREGADA` | vista `avanzar_estado` |
| `Encomienda` | Baja lógica (`activo=False`), no borrado físico | vista `baja_encomienda` |
| `CierreCaja` | Un cierre por día/usuario/agencia | `UniqueConstraint(fecha, usuario, agencia)` |
| `AuditLog` | **Append-only**: un registro guardado no puede modificarse (`save()` lanza `ValueError` si ya tiene `pk`) | `AuditLog.save()` |

### Decisiones de borrado

- `PROTECT` en relaciones históricas (rutas, salidas, pasajes, usuarios con
  actividad) para no perder trazabilidad; las vistas de eliminación comprueban
  dependencias y ofrecen baja lógica/desactivación cuando corresponde.
- `SET_NULL` donde el histórico puede sobrevivir sin el relacionado (agencia
  de un usuario, salida de una encomienda).

---

## 4. Flujos principales

### 4.1 Venta y reserva de pasajes

```text
boletero selecciona salida ──▶ /pasajes/salidas/<id>/croquis/
   ├─ GET: muestra croquis (mapa de asientos con estados libres/ocupados)
   └─ POST asiento + datos pasajero + accion=VENDIDO|RESERVADO
         ├─ valida que el asiento esté libre (BD lo impone con constraint)
         ├─ VENDIDO: crea Pasaje estado=VENDIDO, precio de la ruta
         └─ RESERVADO: crea Pasaje estado=RESERVADO, límite +30 min
Confirmar reserva → estado VENDIDO, limpia fecha_limite_reserva
Anular → permitido solo si faltan > 2 h; estado ANULADO
Postergar → permitido solo si faltan > 2 h; nuevo Pasaje en salida destino
Reserva vencida → se marca ANULADA al consultar (libera el asiento)
Manifiesto → /pasajes/salidas/<id>/manifiesto/ (HTML imprimible)
```

### 4.2 Encomiendas

```text
encargado registra encomienda (ruta, salida opcional, remitente, destinatario, peso)
   → monto calculado automáticamente, código de guía generado
   → estado RECIBIDA
avanzar → EN_TRANSITO → EN_DESTINO → ENTREGADA
baja lógica → activo=False
Público: /seguimiento/?codigo=ENC-AAAA-NNNN (sin login, sin exponer datos sensibles)
```

### 4.3 Finanzas

- **Cierre de caja** (`/finanzas/cierre-caja/`): agrega pasajes vendidos,
  encomiendas y anulaciones del usuario/agencia para el día y crea/actualiza un
  `CierreCaja` (restricción única diaria).
- **Reportes** (`/finanzas/reportes/`, solo ADMIN/JEFE): filtros por rango de
  fechas; exportación `export=excel` (openpyxl) y `export=pdf` (xhtml2pdf con
  plantilla `reporte_pdf.html`).
- **Dashboard** (`/panel/`): métricas del día/semana, alertas y accesos según rol.

### 4.4 Flota

CRUD completo para agencias, rutas, buses, conductores y salidas, con
búsqueda, filtros, activación/desactivación (`toggle`) y confirmación antes de
eliminar/cancelar. El detalle de bus muestra el croquis de asientos. Cancelar
una salida anula sus pasajes activos.

### 4.5 Venta online pública

```text
/online/ (sin login)
  ├─ Landing: rutas con salidas PROGRAMADA activas y buscador (origen, destino, fecha)
  ├─ /online/salidas/ → lista salidas disponibles (≥ antelación mínima)
  ├─ /online/salidas/<id>/ → croquis público de asientos (libres/ocupados)
  ├─ /online/salidas/<id>/reservar/?asiento=<id>
  │     ├─ GET: datos del pasajero (nombre, DNI, teléfono, email) + honeypot
  │     ├─ POST: límite por IP/hora (cache) + CSRF + validación + constraint BD
  │     │        crea Pasaje RESERVADO, canal=WEB, vendedor=None, código VS-…
  │     │        registra auditoría RESERVA_WEB (usuario_username='venta-web')
  │     └─ redirige a la confirmación con el código de la reserva
  ├─ /online/reserva/<codigo>/ → confirmación: código, QR SVG, cuenta regresiva,
  │                               datos personales enmascarados, botón PDF si VENDIDO
  ├─ /online/reserva/<codigo>/ticket/ → ticket imprimible (HTML) + enlace PDF
  ├─ /online/reserva/<codigo>/pdf/ → boleto digital PDF con QR (solo WEB + VENDIDO)
  └─ /online/consulta/?codigo=VS-… → consulta pública por código
Taquilla: /pasajes/lista/?canal=WEB + confirmar reserva (pasa a VENDIDO)
Staff: /pasajes/abordaje/ (verificación y registro de abordaje, ver 4.7)
Expiración: reservas vencidas → ANULADO "Reserva vencida automáticamente."
            (barrido perezoso al consultar/listar/croquis; sin cron)
```

- **Separación de layouts y accesos:** la raíz `/` redirige a la tienda pública
  `/online/` sin login; el sitio público (venta online, checkout simulado y
  seguimiento de encomiendas) usa `templates/base_public.html` con navegación
  solo de comprador (Comprar Pasajes, Consultar mi reserva y Rastrear
  Encomienda); no muestra ningún enlace de acceso al personal, botón **Panel
  interno** ni menús de cuenta/internos, ni siquiera si hay una sesión de staff
  abierta. El layout interno (`templates/base.html`) vive bajo `/panel/`
  (protegido con `login_required`), conserva los menús por rol y ofrece **Ver
  sitio público** en el menú de usuario. `/login/` es una pantalla exclusiva de
  personal a la que se entra por URL directa; los compradores nunca necesitan
  iniciar sesión.
- **Privacidad:** en las pantallas públicas el DNI, teléfono y correo se
  muestran enmascarados (`71****67`, `99***77`, `ro***@example.com`); el código
  de reserva actúa como token de acceso no adivinable (≈ 40 bits).
- **Antelación y salidas:** solo se publican salidas `PROGRAMADA` activas, con
  ruta activa y al menos `VENTA_ONLINE_MINUTOS_ANTELACION` (30 min) de antelación;
  lo anterior devuelve 404/redirección.
- **Antiabuso:** honeypot `website`, límite `VENTA_ONLINE_MAX_RESERVAS_POR_HORA`
  (10 por IP/hora, cache Django; `0` desactiva), CSRF obligatorio y rate
  limiting en Nginx (`/online/` y `reservar`). El precio siempre se toma de la
  ruta, nunca del POST.
- **Pago:** en línea con la app `pagos` (ver 4.6) si `PAGOS_PROVIDER` no es
  `ninguno`; en caso contrario, o si el pasajero lo prefiere, la reserva se
  confirma presencialmente en taquilla o en la agencia de origen mostrando
  código/QR. Confirmar o anular en taquilla cancela los intentos `PENDIENTE`.

### 4.6 Pagos online

```text
/online/pagos/ (app pagos)
  ├─ POST /online/pagos/reserva/<codigo>/pagar/ (CSRF, rate limit)
  │     ├─ exige Pasaje canal=WEB, estado RESERVADO y vigente
  │     ├─ crea Pago PENDIENTE: monto=Pasaje.precio, moneda=PAGOS_MONEDA,
  │     │  proveedor activo, referencia PAGO-…
  │     ├─ simulado → checkout local /online/pagos/simulado/<ref>/ (solo dev/tests)
  │     ├─ mercadopago → preferencia Checkout Pro (init_point / sandbox_init_point)
  │     └─ audita PAGO_INICIADO (usuario_username='venta-web') y redirige al checkout
  ├─ GET /online/pagos/retorno/?ref=… → concilia consultando la API (no confía en la URL)
  ├─ POST /online/pagos/webhook/ (CSRF exento; solo con proveedor mercadopago)
  │     ├─ valida firma HMAC SHA-256 x-signature con MERCADOPAGO_WEBHOOK_SECRET
  │     ├─ consulta GET /v1/payments/<id> en la API de Mercado Pago
  │     ├─ compara external_reference, monto y moneda contra el Pago local
  │     └─ procesa el resultado de forma idempotente
  └─ Resultado:
        APROBADO + reserva vigente → Pasaje VENDIDO (fecha_limite_reserva=None)
                                     + PAGO_CONFIRMADO
        APROBADO + reserva vencida/anulada o pasaje ya vendido
                                     → Pago REEMBOLSO_PENDIENTE + nota en Pasaje
                                       + PAGO_OBSERVADO (reembolso manual)
        RECHAZADO/CANCELADO          → no libera el asiento; PAGO_RECHAZADO;
                                       se puede reintentar dentro del plazo
        PENDIENTE                    → solo actualiza metadata (external_id, método, payload)
```

- **Proveedores:** `simulado` (desarrollo/tests; checkout local con botones
  aprobar/rechazar), `mercadopago` (Checkout Pro por REST con `urllib`, sin SDK)
  y `ninguno` (deshabilita el pago online; la reserva se confirma en taquilla).
  En `production.py`/`staging.py` el arranque falla si `PAGOS_PROVIDER` es
  `simulado` o desconocido; con `mercadopago` exige `MERCADOPAGO_ACCESS_TOKEN`
  y `MERCADOPAGO_WEBHOOK_SECRET`.
- **Idempotencia y concurrencia:** `procesar_resultado_pago()` bloquea la fila
  del pago y del pasaje (`select_for_update`) dentro de una transacción; repetir
  la misma notificación no duplica efectos ni auditoría, y la restricción única
  parcial impide dos pagos aprobados para el mismo pasaje. Un aprobado tardío
  sobre un pasaje ya vendido o una reserva vencida nunca revive la reserva:
  pasa a `REEMBOLSO_PENDIENTE` con observación en el pasaje y auditoría
  `PAGO_OBSERVADO` para gestión manual.
- **Conciliación:** el retorno desde Mercado Pago consulta el pago por
  `payment_id` en la API y valida referencia, monto y moneda; los parámetros de
  la URL (`status=approved`) nunca se toman como verdad. Si el pago aún no está
  aprobado, la reserva sigue vigente hasta su vencimiento.
- **Reintentos:** un pago rechazado/cancelado deja la reserva `RESERVADO` y el
  pasajero puede iniciar un nuevo intento (nueva referencia) o pagar en taquilla.
- **Visibilidad:** la confirmación pública muestra botón de pago o badge de
  pagado/pendiente/rechazado; `/pasajes/lista/` muestra badges de pago y
  reembolso pendiente; Django Admin expone `Pago` en modo solo lectura.
- **Auditoría:** `PAGO_INICIADO`, `PAGO_CONFIRMADO`, `PAGO_RECHAZADO` y
  `PAGO_OBSERVADO` con referencia, proveedor, monto, moneda, estado, `external_id`
  y método (sin tokens ni datos de tarjeta).

### 4.7 Ticket QR, boleto PDF y abordaje

```text
Boleto digital (app venta_online)
  GET /online/reserva/<codigo>/pdf/ (público, rate limit Nginx zona boletos)
    ├─ expira reserva si venció; exige Pasaje canal=WEB y estado VENDIDO (si no → 404)
    ├─ URL de verificación = URL absoluta pública /online/reserva/<codigo>/
    ├─ QR PNG en memoria (qrcode) + ReportLab → PDF (sin archivos temporales)
    ├─ DNI enmascarado (71****67), datos de ruta/asiento/bus/embarque/precio,
    │  estado VENDIDO, pago (Pagado en línea / taquilla) y notas
    └─ Content-Disposition: attachment; filename="boleto-VS-XXXXXXXX.pdf"
       Cache-Control: private, no-store

Verificación y abordaje (staff: ADMIN | JEFE | BOLETERO)
  GET/POST /pasajes/abordaje/?q=<código | URL del QR | DNI>
    ├─ extrae VS-XXXXXXXX de texto/URL escaneada → redirige al detalle del boleto
    ├─ DNI (8 dígitos): 1 resultado → redirige; varios → lista; ninguno → aviso
    └─ muestra salidas próximas activas PROGRAMADA/EN_CURSO (desde −6 h) con
       conteos vendidos / abordados / pendientes / reservados
  GET/POST /pasajes/abordaje/<pasaje_id>/
    ├─ expira reserva si venció; evalúa estado del boleto y de la salida
    ├─ POST accion=abordar → registrar_abordaje() atómico (select_for_update)
    │     → guarda fecha_abordaje + abordado_por; audita ABORDAJE
    ├─ POST accion=revertir (solo ADMIN/JEFE) → revertir_abordaje()
    │     → limpia campos; audita REVERTIR_ABORDAJE con datos anteriores
    └─ enlace "Verificar abordaje (staff)" en la confirmación pública si hay sesión staff
```

- **Reglas de validez:** solo se registra abordaje para pasajes `VENDIDO`, con la
  salida activa en estado `PROGRAMADA` o `EN_CURSO`; se rechazan reservas,
  anulados, postergados, salidas canceladas/finalizadas y boletos ya abordados.
  El registro es atómico e idempotente: repetir el POST no pisa la fecha/usuario
  ni duplica la auditoría. Un pasaje con abordaje registrado ya no se puede
  anular ni postergar.
- **Reversión:** solo `ADMIN` o `JEFE`; el boleto vuelve a quedar pendiente de
  abordaje y la acción guarda en auditoría la fecha y el usuario anteriores.
- **PDF y QR:** el QR del PDF sigue apuntando a la URL pública de verificación
  (no contiene datos personales); la descarga solo existe para boletos `WEB`
  `VENDIDO` y mantiene el DNI enmascarado. Se genera en memoria con ReportLab y
  `qrcode` (PNG).
- **Visibilidad:** `/pasajes/lista/` muestra badge **Abordado** y acciones de
  abordaje/PDF; el manifiesto incluye la columna **Abordaje** y el resumen
  `abordados / total`; Django Admin muestra `fecha_abordaje` y `abordado_por`
  como solo lectura.

### 4.8 Auditoría

```text
Acciones de negocio (vistas) ──▶ auditoria.services.registrar_auditoria(...)
Señales auth (login/logout/fallo) ──▶ auditoria.signals
Django Admin (mixin) ──▶ altas/ediciones/bajas y cambios de precio
        │
        ▼
AuditLog (usuario, username histórico, acción, entidad, entidad_id,
          descripción, datos JSON normalizados, IP, User-Agent, fecha)
        │
        ├─ /auditoria/?q=&usuario=&accion=&entidad=&desde=&hasta=&page=
        └─ /auditoria/?export=csv (mismos filtros, BOM UTF-8, celdas seguras)
```

- **Qué se registra:** login, logout, login fallido, cambio de contraseña;
  alta/edición/baja/activación/desactivación de usuarios, agencias, rutas,
  buses, conductores y salidas; cambios de precio de rutas (`CAMBIO_PRECIO`);
  venta, reserva, confirmación, anulación y postergación de pasajes; reservas
  de venta online (`RESERVA_WEB`); pagos online (`PAGO_INICIADO`,
  `PAGO_CONFIRMADO`, `PAGO_RECHAZADO`, `PAGO_OBSERVADO`); abordaje
  (`ABORDAJE`, `REVERTIR_ABORDAJE`); registro,
  avance y baja de encomiendas; cierre de caja; cancelación y cambio de estado
  de salidas; exportación de reportes; altas/ediciones/bajas hechas desde Django
  Admin (con `datos.admin = true`).
- **Resiliencia:** `registrar_auditoria` captura cualquier excepción, la
  registra en el logger `apps.auditoria` y devuelve `None`; nunca interrumpe la
  operación de negocio.
- **Privacidad:** no se guardan contraseñas ni tokens; en el admin los campos
  `password` se enmascaran como `***`.
- **Consulta:** vista `/auditoria/` restringida a `ADMIN` (superusuario o rol
  `ADMIN`) con paginación de 30 registros; `AuditLog` también está registrado en
  Django Admin en modo solo lectura (`add`/`change`/`delete` deshabilitados).

---

## 5. Permisos y seguridad de acceso

- `usuarios/decorators.py` define decoradores/helpers de rol (equivalente a
  `login_required` + comprobación de rol), redirigiendo a login con `next`
  seguro o al dashboard cuando no hay permiso.
- Matriz resumida:

| Zona | ADMIN | JEFE | BOLETERO | ENCOMIENDAS | Público |
|---|---|---|---|---|---|
| Dashboard / perfil propio | ✔ | ✔ | ✔ | ✔ | ✖ |
| Ver/crear/editar/activar usuarios | ✔ | ✔ (solo su agencia, sin ADMIN) | ✖ | ✖ | ✖ |
| Eliminar usuarios | ✔ | ✖ | ✖ | ✖ | ✖ |
| Ver/crear/editar/activar flota (agencias, rutas, buses, conductores, salidas) y croquis de bus | ✔ | ✔ | ✖ | ✖ | ✖ |
| Eliminar agencia/ruta/bus/conductor | ✔ | ✖ | ✖ | ✖ | ✖ |
| Cancelar salida y cambiar su estado | ✔ | ✔ | ✖ | ✖ | ✖ |
| Croquis, venta, reserva, confirmar, anular, postergar y manifiesto | ✔ | ✔ | ✔ | ✖ | ✖ |
| Verificar boleto y registrar abordaje | ✔ | ✔ | ✔ | ✖ | ✖ |
| Revertir abordaje | ✔ | ✔ | ✖ | ✖ | ✖ |
| Encomiendas (listar, registrar, avanzar, baja) | ✔ | ✔ | ✖ | ✔ | ✖ |
| Cierre de caja | ✔ | ✔ | ✔ | ✔ | ✖ |
| Reportes y exportaciones | ✔ | ✔ | ✖ | ✖ | ✖ |
| Auditoría (consultar y exportar CSV) | ✔ | ✖ | ✖ | ✖ | ✖ |
| Venta online pública (buscar, reservar, consultar) | ✔ | ✔ | ✔ | ✔ | ✔ |
| Pago online (iniciar checkout, retorno, webhook) | ✔ | ✔ | ✔ | ✔ | ✔ |
| Consulta de pagos online en Django Admin | ✔ | ✖ | ✖ | ✖ | ✖ |
| Seguimiento de encomienda | ✔ | ✔ | ✔ | ✔ | ✔ |
| Health checks | ✔ | ✔ | ✔ | ✔ | ✔ |

Notas:

- Las vistas de gestión de usuarios para `JEFE` solo operan sobre usuarios de
  su misma agencia y nunca sobre cuentas `ADMIN` (`_queryset_gestionable`).
- La matriz exacta se valida en los tests de integración (`tests/test_views.py`).

---

## 6. Infraestructura de despliegue

```text
docker/
├── Dockerfile               # multi-stage builder → production (python:3.12-slim, usuario appuser)
├── entrypoint.sh            # wait_for_db → migrate → collectstatic → (seed opcional) → exec CMD
├── docker-compose.yml       # dev: web (runserver) + db + redis (+ nginx opcional)
├── docker-compose.prod.yml  # prod: db + redis + web (Gunicorn) + nginx + certbot (perfil ssl)
├── nginx/
│   ├── prod.conf            # plantilla envsubst (${DOMAIN}); TLS, CSP, rate limit, proxy
│   ├── proxy_params         # cabeceras X-Forwarded-*, keepalive, timeouts
│   ├── bootstrap.conf       # Nginx temporal solo para challenge ACME
│   └── dev.conf             # proxy simple de desarrollo
├── letsencrypt/             # certificados (ignorado por git)
├── certbot-webroot/         # webroot ACME (ignorado por git)
├── backups/                 # respaldos locales (ignorado por git)
└── init-db/                 # scripts SQL opcionales de inicialización de PostgreSQL
```

- **Volúmenes con nombre:** `postgres_data`, `redis_data`, `static_data`,
  `media_data`, `logs_data` (proyecto Compose `ventosur`).
- **Entrypoint idempotente:** cada arranque espera BD, migra y recolecta
  estáticos. Variables: `RUN_SEED=True` (datos demo), `RUN_MIGRATE=False`.
- **Build de la imagen:** instala `requirements.txt` en `/opt/venv`; el stage
  final copia el venv, el código y crea directorios con propietario `appuser`.
  `collectstatic` se ejecuta en build con valores ficticios de las variables
  obligatorias (no persistidos en la imagen). `--build-arg INSTALL_DEV=true`
  añade `requirements-dev.txt` (usado por el compose de desarrollo).
- **Nginx como plantilla:** `prod.conf` se monta en
  `/etc/nginx/templates/nginx.conf.template`; la imagen oficial sustituye
  `${DOMAIN}` y escribe `/etc/nginx/nginx.conf` al arrancar.

Scripts operativos (`scripts/`):

| Script | Función |
|---|---|
| `init-ssl.sh` | Primera emisión del certificado Let's Encrypt (Nginx temporal + Certbot webroot). |
| `renew-ssl.sh` | Renueva certificados y recarga Nginx si hubo renovación (para cron). |
| `deploy.sh [--pull]` | Construye, levanta el stack y verifica `/health/`. |
| `backup.sh` | `pg_dump` + media comprimidos en `docker/backups`, con retención. |
| `restore.sh <archivo>` | Restaura un volcado SQL comprimido. |

---

## 7. Testing

- `pytest.ini` fija `DJANGO_SETTINGS_MODULE=config.settings`; `tests/conftest.py`
  fuerza `DJANGO_ENV=testing` antes de cargar settings.
- Settings de test: SQLite en memoria, `LocMemCache`, `MD5PasswordHasher`,
  `StaticFilesStorage` sin manifest y sin `RequestLoggingMiddleware`.
- Fixtures (`tests/conftest.py`): usuarios por rol, agencias, ruta, bus con
  asientos, conductor, salida, pasaje vendido, encomienda recibida y clientes
  autenticados. Los modelos se importan dentro de las fixtures para que
  `django.setup()` ya esté ejecutado.
- Cobertura: `test_flota.py` (modelos y restricciones), `test_pasajes.py`
  (reglas de negocio), `test_encomiendas.py` (tarifas/códigos/estados),
  `test_finanzas.py` (cierres/alertas/agregados) y `test_views.py` (permisos,
  CRUD, flujos completos, exports, health checks). `test_auditoria.py` cubre el
  modelo inmutable, servicios, señales de autenticación, permisos de la vista,
  filtros, CSV (incluida neutralización de fórmulas) y el registro generado por
  cada flujo de negocio y desde Django Admin. `test_venta_online.py` cubre la
  landing, búsqueda/filtros, croquis, reserva válida e inválida, concurrencia,
  honeypot, CSRF, rate limit, expiración, QR, enmascaramiento, consulta e
  integración con taquilla y reportes. `test_pagos.py` cubre el modelo `Pago`,
  proveedores (simulado y Mercado Pago con `urlopen` mockeado), inicio de
  checkout, aprobación/rechazo, idempotencia, pagos duplicados, reservas
  vencidas, reembolsos, firma de webhook, conciliación de retorno, validación
  de producción y admin de solo lectura. `test_ticket_qr.py` cubre la generación
  de QR PNG/PDF, descarga solo de boletos web `VENDIDO`, enlaces en
  confirmación/ticket, permisos de abordaje, búsqueda por código/URL/DNI, panel
  de salidas próximas, registro idempotente, estados/salidas inválidas,
  reversión solo `ADMIN`/`JEFE`, bloqueo de anulación/postergación tras abordar,
  auditoría e integración con lista, manifiesto y Django Admin.

---

## 8. Decisiones de diseño destacadas

1. **Settings por entorno en un paquete** en lugar de un único `settings.py`:
   facilita staging/producción sin condicionales dispersos.
2. **Fallar rápido en producción** si faltan secretos obligatorios.
3. **Integridad de negocio en la base de datos** (restricciones únicas y
   parciales) y no solo en vistas: evita sobreventa incluso con concurrencia.
4. **PostgreSQL en producción, SQLite en desarrollo/tests**: sin dependencia de
   servicios externos para correr `pytest`.
5. **Frontend sin build step**: plantillas Django + Bootstrap por CDN,
   suficiente para el alcance y más simple de mantener/desplegar.
6. **Docker multi-stage** con usuario no root y entrypoint idempotente.
7. **Certbot webroot + Nginx plantilla**: sin acoplar certificados al build y
   con renovación desacoplada vía cron del host.
8. **Logs JSON y correlation ID** para trazabilidad en producción.
9. **Auditoría append-only en base de datos** (además de logs): permite
   consultar y exportar desde la propia aplicación quién cambió qué, con
   historial que sobrevive aunque se elimine la cuenta (`usuario_username`).
10. **Venta online como app separada sin modelos propios**: reutiliza `Pasaje`
    con `canal='WEB'`, `vendedor=None` y un código público único; la integridad
    sigue garantizada por la misma restricción única parcial de asiento.
11. **QR en SVG con `qrcode` (`SvgPathImage`)**: sin Pillow ni archivos
    temporales, se renderiza inline en la plantilla.
12. **Pagos con abstracción de proveedor e idempotencia**: los proveedores
    (`simulado`, `mercadopago`, `ninguno`) se intercambian por configuración sin
    tocar el flujo; el resultado siempre se valida y aplica en servidor con
    monto tomado del `Pasaje`, bloqueo por fila y sin resucitar reservas
    vencidas (se derivan a reembolso manual). La integración con Mercado Pago
    usa la API REST con `urllib`, evitando dependencias externas.
13. **Boleto PDF con QR generado en memoria y abordaje atómico**: ReportLab ya
    estaba disponible por `xhtml2pdf`; el PDF se arma en memoria con el QR PNG
    de `qrcode` (sin archivos temporales ni dependencias nuevas). El abordaje se
    modela en `Pasaje` (`fecha_abordaje` + `abordado_por` PROTECT) y se registra
    con `select_for_update`, de modo que el estado del boleto es la única fuente
    de verdad y el QR público no necesita firma offline: el staff siempre valida
    contra la base de datos.
