# Seguridad — VentoSur

Este documento describe los controles de seguridad implementados, la
configuración recomendada para producción y las tareas de mantenimiento.

---

## 1. Principios

- **Sin secretos en el repositorio:** `.env*` está en `.gitignore`; solo se
  versionan `.env.example` y `.env.production.example` con valores de ejemplo.
- **Fallo seguro en producción:** `config/settings/production.py` lanza
  `ValueError` al importarse si faltan `DJANGO_SECRET_KEY`, `DB_PASSWORD` o
  `ALLOWED_HOSTS`; `DJANGO_DEBUG` no puede activarse por variable de entorno en
  producción (`DEBUG = False` fijo).
- **Mínimo privilegio:** contenedor de la app como usuario `appuser` (no root);
  PostgreSQL y Redis no publican puertos al exterior en producción; solo Nginx
  escucha en 80/443.
- **Defensa en profundidad:** validación en formularios + restricciones de
  integridad en base de datos + cabeceras en Nginx y middleware.

---

## 2. Controles implementados

### 2.1 Autenticación y autorización

- Modelo de usuario propio (`usuarios.Usuario`) con roles `ADMIN`, `JEFE`,
  `BOLETERO`, `ENCOMIENDAS` y `AUTH_USER_MODEL` configurado.
- Decorador `usuarios.decorators.rol_requerido`: exige sesión autenticada,
  redirige al login conservando `next`, y para roles no autorizados muestra
  mensaje y redirige al dashboard (sin filtrar información).
- `is_staff`/`is_superuser` solo se asignan al usuario `admin` creado por
  `seed.py` (demo) o manualmente; el Django Admin usa `ADMIN_URL` configurable.
- Validadores de contraseña de Django activos (`AUTH_PASSWORD_VALIDATORS`) y
  cambio de contraseña desde el perfil.
- Los intentos de login fallidos, logins y logouts se registran en el logger
  `django.security` / `apps.requests` y, de forma persistente, en `AuditLog`
  mediante las señales de autenticación de `auditoria/signals.py`.
- La vista `/auditoria/` exige rol `ADMIN` (o superusuario); los demás roles
  son redirigidos al dashboard sin acceso a datos.

### 2.2 Sesiones y CSRF

- `SESSION_COOKIE_HTTPONLY = True` (base), `SESSION_COOKIE_SECURE = True` y
  `CSRF_COOKIE_SECURE = True` en producción.
- Sesiones en Redis (`SESSION_ENGINE = cache`) en producción; expiración de
  24 h con guardado en cada request (`SESSION_SAVE_EVERY_REQUEST`).
- `CSRF_TRUSTED_ORIGINS` configurable por variable de entorno; los
  formularios usan `{% csrf_token %}` y las vistas sensibles (logout,
  eliminaciones, toggles, avanzar estado, etc.) reciben POST.

### 2.3 HTTPS y cabeceras

| Control | Dónde |
|---|---|
| Redirección HTTP → HTTPS (301) | Nginx `prod.conf` |
| TLS 1.2/1.3, cifrados modernos, OCSP stapling | Nginx |
| HSTS 1 año, includeSubDomains, preload | Nginx + Django (`production.py`) |
| `SECURE_PROXY_SSL_HEADER` para confiar en `X-Forwarded-Proto` de Nginx | `production.py` |
| Cookies `Secure` + `HttpOnly` | Django |
| `Content-Security-Policy` (self + jsDelivr + Google Fonts, sin objetos, `frame-ancestors 'none'`) | Nginx |
| `X-Frame-Options: DENY` | Nginx + middleware + Django |
| `X-Content-Type-Options: nosniff` | Nginx + middleware |
| `Referrer-Policy: strict-origin-when-cross-origin` | Nginx + middleware |
| `Permissions-Policy` (geolocation, camera, micrófono, etc.) | Nginx + middleware |
| `server_tokens off` | Nginx |

> Nginx oculta con `proxy_hide_header` las cabeceras equivalentes que añade
> Django y emite la versión definitiva (sin duplicados) en producción.
>
> La CSP permite `'unsafe-inline'` en `script-src`/`style-src` porque las
> plantillas usan atributos/estilos en línea y Bootstrap CDN. Si en el futuro
> se eliminan los scripts en línea, puedes endurecerla.

### 2.4 Rate limiting y exposición

- Nginx limita `/login/` y `/admin/` a `5 r/m` por IP con ráfaga de 3.
- `/api/` (si se implementa) limitado a `10 r/s` con ráfaga de 20.
- Venta online: `/online/` limitado a `60 r/m` (ráfaga 30) y el POST de reserva
  (`/online/salidas/<id>/reservar/`) a `10 r/m` (ráfaga 5) por IP; además,
  Django aplica un límite configurable de intentos de reserva por IP/hora
  (`VENTA_ONLINE_MAX_RESERVAS_POR_HORA`, 10 por defecto) con cache.
- Pagos online: el POST de inicio de pago
  (`/online/pagos/reserva/<codigo>/pagar/`) usa la zona `reservas` (`10 r/m`,
  ráfaga 5); el retorno (`/online/pagos/retorno/`) `30 r/m` (ráfaga 10) y el
  webhook (`/online/pagos/webhook/`) `120 r/m` (ráfaga 60). La autenticidad del
  webhook no depende de la IP sino de la firma HMAC y de la consulta
  servidor-a-servidor.
- Descarga del boleto PDF: la ruta `/online/reserva/<codigo>/pdf/` usa la zona
  `boletos` (`15 r/m`, ráfaga 5) por IP, porque cada descarga genera un QR y un
  PDF en el servidor; el resto de `/online/` mantiene `60 r/m`.
- Límite de conexiones por IP en `/admin/` y tamaño máximo de subida 12 MB.
- PostgreSQL y Redis **no** se publican en puertos del host en producción;
  Gunicorn solo escucha en `127.0.0.1:8000`.
- Bloqueo en Nginx de archivos sensibles (`.git`, `.env`, `.htaccess`, `.py`,
  `.sql`, `.db`, `.log`, `.conf`, `.ini`, etc.) y scripts en `/media/`.

### 2.5 Integridad de datos y lógica de negocio

- Restricción única parcial en `Pasaje` (`salida`, `asiento` para estados
  `RESERVADO`/`VENDIDO`): impide sobreventa a nivel de base de datos.
- `UniqueConstraint` en `Ruta(origen, destino)`, `Asiento(bus, numero)`,
  `Encomienda.codigo_guia`, `CierreCaja(fecha, usuario, agencia)` y
  `Pasaje.codigo` (código público `VS-XXXXXXXX` generado con `secrets`, sin
  caracteres ambiguos).
- `PROTECT` en claves foráneas históricas y bajas lógicas (`activo=False`) para
  no destruir trazabilidad.
- Reglas temporales (reserva de 30 min configurable, anulación/postergación
  hasta 2 h antes) aplicadas en el servidor.
- **Venta online:** el precio se toma siempre de la ruta (nunca del POST); el
  asiento se protege con la restricción única parcial (concurrencia → error de
  integridad controlado, sin sobreventa); solo se publican salidas `PROGRAMADA`
  activas con antelación mínima; el honeypot `website` descarta bots y el POST
  exige CSRF.
- **Pagos online:** el monto y la moneda se fijan en servidor desde
  `Pasaje.precio` y `PAGOS_MONEDA`; un `UniqueConstraint` parcial garantiza un
  solo pago `APROBADO` por pasaje; `procesar_resultado_pago()` es atómico e
  idempotente (`select_for_update`); los webhooks exigen firma `x-signature`
  HMAC-SHA256 válida (`hmac.compare_digest`) y siempre se confirma el estado
  consultando la API de Mercado Pago; se comparan `external_reference`, monto y
  moneda. Los parámetros de la URL de retorno (`status=approved`, etc.) no se
  consideran confiables: se concilia por `payment_id` contra la API. Un pago
  aprobado con reserva vencida/anulada o pasaje ya vendido no revive la reserva:
  queda `REEMBOLSO_PENDIENTE` con observación y auditoría `PAGO_OBSERVADO`. En
  producción/staging `PAGOS_PROVIDER=simulado` está prohibido y `mercadopago`
  exige credenciales al arrancar. El webhook es `csrf_exempt` por ser una
  llamada máquina-a-máquina, pero solo se atiende con el proveedor
  `mercadopago` y tras validar la firma.
- **Ticket QR y abordaje:** la descarga del boleto PDF solo responde para
  pasajes de canal `WEB` en estado `VENDIDO` (las reservas vencidas se expiran
  antes de comprobar y el resto de casos devuelve 404, incluidos pasajes de
  taquilla); el PDF mantiene el DNI enmascarado, se sirve con
  `Cache-Control: private, no-store` y no embebe la respuesta de pago ni tokens.
  El QR apunta únicamente a la URL pública de verificación, sin datos
  personales. Las vistas `/pasajes/abordaje/` exigen rol
  `ADMIN`/`JEFE`/`BOLETERO`; el detalle staff muestra los datos completos solo
  tras autenticación porque el personal debe contrastar el DNI físico. El
  abordaje se registra con `select_for_update` y solo para boletos `VENDIDO`
  con salida activa `PROGRAMADA`/`EN_CURSO`, sin duplicados; revertir exige
  `ADMIN`/`JEFE`; un boleto abordado ya no se puede anular ni postergar. La
  búsqueda por DNI solo devuelve boletos `VENDIDO`/`RESERVADO` y no revela
  teléfono, correo ni el DNI de terceros en el listado.
- **Privacidad en pantallas públicas:** DNI, teléfono y correo se enmascaran;
  el código de reserva (≈ 40 bits de entropía) es el token de acceso. No se
  exponen pasajes de taquilla ni datos completos del pasajero sin sesión.
  La referencia de pago (~ 80 bits) también actúa como token no adivinable del
  checkout; `Pago.payload` guarda la respuesta de la pasarela solo en BD
  (visible para administradores en modo solo lectura) y la auditoría no guarda
  tokens ni datos de tarjeta.

### 2.6 Registro y monitoreo

- Logging JSON en producción (`django.log`, `errors.log`, `security.log`) con
  rotación; `X-Correlation-ID` en cada request/respuesta para trazabilidad.
- Health checks sin autenticación (`/health/`, `/health/ready/`,
  `/health/live/`) que no exponen configuración sensible (solo estado,
  versión y entorno).
- **Auditoría persistente (`AuditLog`):** registra accesos (login, logout,
  login fallido) y operaciones sensibles de negocio (usuarios, flota y precios,
  salidas, pasajes, reservas de venta online (`RESERVA_WEB` con
  `usuario_username='venta-web'`), pagos online (`PAGO_INICIADO`,
  `PAGO_CONFIRMADO`, `PAGO_RECHAZADO` y `PAGO_OBSERVADO`, con
  `usuario_username='venta-web'` en la pasarela simulada y `'pasarela'` en
  webhook/retorno de Mercado Pago), abordaje de pasajes (`ABORDAJE` y
  `REVERTIR_ABORDAJE`), encomiendas, cierres de caja,
  exportaciones y cambios hechos
  desde Django Admin) con usuario, rol, entidad, datos del cambio, IP y
  User-Agent.
  - Registros **append-only**: `AuditLog.save()` rechaza modificar un registro
    existente; en Django Admin está en modo solo lectura (`add`/`change`/`delete`
    deshabilitados).
  - No almacena contraseñas; el campo `password` del admin se enmascara.
  - La exportación CSV neutraliza celdas que comienzan con `=`, `+`, `-`, `@`,
    tabulador o retorno de carro (prevención de inyección de fórmulas) y añade
    BOM UTF-8 para Excel.
  - Si falla la escritura del log de auditoría, el error se registra en
    `apps.auditoria` y la operación de negocio continúa (la auditoría no es un
    punto único de fallo).
- Sentry opcional (`SENTRY_DSN`) con `LoggingIntegration` para errores.
- `config/views.py` no expone ningún endpoint de depuración de errores; si
  quieres probar Sentry, usa una vista temporal eliminándola antes de publicar.

### 2.7 Contenedores y cadena de suministro

- Imagen multi-stage `python:3.12-slim`; solo dependencias de producción
  (`requirements.txt`) en la imagen final; `requirements-dev.txt` solo con
  `--build-arg INSTALL_DEV=true` (desarrollo).
- Usuario `appuser` no root; `collectstatic` en build con variables ficticias
  no persistidas.
- `.dockerignore` evita enviar `.git`, `.env`, tests, docs, `db.sqlite3`,
  logs, etc. al contexto de build.
- CI: Ruff, tests, Bandit (SAST) y `pip-audit`; build de imagen y
  `manage.py check --deploy`. Dependabot configurado en `.github/dependabot.yml`.

---

## 3. Checklist de seguridad para producción

- [ ] `DJANGO_SECRET_KEY` aleatoria (50+ caracteres), única por entorno, fuera
      del repositorio y con acceso restringido al `.env.prod` (`chmod 600`).
- [ ] `DJANGO_DEBUG=False` (forzado por `production.py`) y nunca `RUN_SEED=True`
      en producción real.
- [ ] `ALLOWED_HOSTS` limitado a los dominios reales (sin `*`).
- [ ] `ADMIN_URL` personalizada (no `admin/`) y idealmente protegida además por
      VPN/IP allowlist o Basic Auth en Nginx.
- [ ] Contraseñas de PostgreSQL y Redis robustas y distintas entre entornos
      (usar `openssl rand -hex 24` para evitar problemas de escapado en URLs).
- [ ] Firewall del VPS: solo 22 (idealmente con llaves SSH, sin password), 80 y
      443. Comprobar que 5432/6379/8000 no son accesibles desde Internet.
- [ ] Certificado SSL emitido y renovación automática por cron verificada
      (`bash scripts/renew-ssl.sh` de prueba).
- [ ] Respaldos automáticos (`backup.sh`), copia externa y **prueba de
      restauración** realizada.
- [ ] Superusuario creado manualmente con contraseña fuerte; usuarios demo
      (`123456`) no existen en producción.
- [ ] Si se cambia `ADMIN_URL`, actualizar la `location` de rate limiting en
      `docker/nginx/prod.conf`.
- [ ] `pip-audit`/Dependabot revisados y actualizaciones de seguridad aplicadas.
- [ ] Rotación de logs/backups y monitorización del disco.
- [ ] Política de contraseñas y formación básica a los usuarios (no compartir
      cuentas; usar cuentas por persona para que el cierre de caja y los
      registros de auditoría sean correctos).
- [ ] Revisión periódica de `/auditoria/` por el `ADMIN` (login fallidos,
      cambios de precios/usuarios, anulaciones, pagos `PAGO_OBSERVADO` con
      reembolso pendiente, reversiones `REVERTIR_ABORDAJE`) y protección del
      acceso al Django Admin donde se consultan `AuditLog` y `Pago`.
- [ ] `PAGOS_PROVIDER` definido explícitamente (`mercadopago` o `ninguno`); si
      es `mercadopago`, `MERCADOPAGO_ACCESS_TOKEN` y
      `MERCADOPAGO_WEBHOOK_SECRET` configurados en `.env.prod` y webhook
      registrado en el panel de Mercado Pago apuntando a
      `https://<DOMAIN>/online/pagos/webhook/` (evento *Pagos*). Nunca
      `simulado` en producción (el arranque lo bloquea).
- [ ] CSP de Nginx con `form-action` limitado a `'self'` y a los dominios de
      Mercado Pago; si se cambia de pasarela, actualizar la CSP.
- [ ] Tras un pago aprobado, revisar que el webhook y el retorno respondan 200 y
      que `/pasajes/lista/?canal=WEB` muestre el boleto como vendido y pagado.
- [ ] Boleto digital y abordaje: descargar el PDF de un boleto web `VENDIDO`,
      comprobar el QR y que un boleto `RESERVADO`/`ANULADO` no descargue; con un
      usuario `BOLETERO`, verificar la búsqueda por código/URL/DNI, registrar un
      abordaje de prueba, comprobar que el segundo intento se rechaza y que
      `/auditoria/?accion=ABORDAJE` lo muestra; confirmar que revertir solo está
      disponible para `ADMIN`/`JEFE` y queda como `REVERTIR_ABORDAJE`.

---

## 4. Gestión de secretos

### Dónde viven

- **Desarrollo:** `.env` local (ignorado por git). Solo valores de prueba.
- **Producción:** `/opt/ventosur/.env.prod` con permisos `600`, propiedad
  del usuario que despliega. Docker Compose lo inyecta como variables de
  entorno del contenedor `web`; nunca se hornea en la imagen.

### Rotación

| Secreto | Procedimiento |
|---|---|
| `DJANGO_SECRET_KEY` | Cambiar en `.env.prod` y `bash scripts/deploy.sh`. Invalida sesiones/firmas existentes (los usuarios deben volver a iniciar sesión). |
| `DB_PASSWORD` | Cambiar en PostgreSQL (`ALTER USER ventosur WITH PASSWORD '...'`) y actualizar `.env.prod`; recrear `web` y `redis` si aplica. El volumen conserva la contraseña inicial, por lo que no basta con cambiar el `.env.prod`. |
| `REDIS_PASSWORD` | Cambiar en `.env.prod` y recrear `redis` y `web` (Redis guarda la contraseña en `redis.conf`/argumentos al arrancar desde el entorno). |
| `EMAIL_HOST_PASSWORD` / `SENTRY_DSN` | Actualizar `.env.prod` y redesplegar. |
| `MERCADOPAGO_ACCESS_TOKEN` | Regenerar el access token en el panel de Mercado Pago, actualizar `.env.prod` y redesplegar. El token anterior deja de funcionar al instante. |
| `MERCADOPAGO_WEBHOOK_SECRET` | Generar/rotar el secreto de firma en el panel de Mercado Pago, actualizar `.env.prod` y redesplegar. Durante la transición pueden rechazarse notificaciones con firma antigua (se concilian al volver desde el checkout o reintentar el webhook). |
| Certificados SSL | Renovación automática por Certbot; forzar con `certbot renew --force-renewal` y `docker compose ... exec nginx nginx -s reload`. |

### Buenas prácticas

- Nunca commitear `.env.prod`, certificados, claves privadas ni volcados SQL.
- No reutilizar contraseñas entre staging y producción.
- Restringir el acceso SSH y usar autenticación por clave pública; desactivar
  login de root y `PasswordAuthentication` si es posible.
- Revisar periódicamente los logs de `django.security` y accesos de Nginx.

---

## 5. Respuesta ante incidentes

1. **Contener:** si se sospecha compromiso de credenciales, rotar
   `DJANGO_SECRET_KEY`, contraseñas de BD/Redis y cuentas de usuario afectadas;
   recrear contenedores.
2. **Aislar:** si el servidor está comprometido, cortar el tráfico (cerrar
   80/443 en el firewall del proveedor), preservar evidencia (snapshots, logs)
   y reconstruir desde una imagen limpia con la configuración actualizada.
3. **Evaluar alcance:** revisar `logs/errors.log`, `logs/security.log`, logs de
   Nginx, Sentry y la pantalla `/auditoria/` (filtrando por usuario, acción o
   fechas, y exportando CSV); identificar accesos y cambios no autorizados.
4. **Recuperar:** restaurar el último respaldo íntegro si los datos se vieron
   afectados (`scripts/restore.sh`) y verificar con `/health/`.
5. **Notificar** según corresponda (responsables del sistema, usuarios) y
   documentar el incidente y las medidas correctivas.

---

## 6. Limitaciones conocidas y mejoras recomendadas

- La CSP permite `'unsafe-inline'` por los estilos/scripts en línea de las
  plantillas; endurecerla requiere mover scripts a archivos estáticos con nonce.
- No hay segundo factor de autenticación (2FA) para el admin; considerar
  `django-otp` o restringir `/admin/` por IP/VPN.
- El rate limiting de login es por IP en Nginx; para ataques distribuidos
  considera `django-axes` (ya no se incluye por defecto) o un WAF.
- No hay cifrado de respaldos en reposo: si se guardan fuera del servidor,
  usar un bucket privado con cifrado y claves gestionadas.
- No se expone un endpoint de depuración de errores tipo `/sentry-debug/`.
- Los archivos en `/media/` se sirven sin autenticación; no subir documentos
  sensibles sin un mecanismo de acceso protegido.
- Los pagos online **no reembolsan automáticamente** desde la aplicación: un
  pago aprobado sobre una reserva vencida/anulada o un pasaje ya vendido queda
  `REEMBOLSO_PENDIENTE` (con observación en el pasaje y auditoría
  `PAGO_OBSERVADO`) y el reembolso se gestiona manualmente en el panel de la
  pasarela. Tampoco hay conciliación automática periódica de pagos pendientes:
  se resuelven por webhook/retorno; los intentos abandonados permanecen
  `PENDIENTE` en BD (no bloquean nuevos intentos).
- La integración con Mercado Pago se validó con pruebas unitarias y mocks de la
  API; antes de cobrar en producción hay que hacer una compra de prueba real en
  sandbox siguiendo `docs/DEPLOYMENT.md`. El proveedor simulado está prohibido
  en producción.
- La venta online no envía correos/SMS todavía: el pasajero conserva su código
  en pantalla y puede consultarlo; el enlace por email llegará con el módulo de
  notificaciones. Si `PAGOS_PROVIDER=ninguno`, la reserva queda `RESERVADO` y
  se confirma en taquilla.
- La CSP de producción incluye `form-action` hacia los dominios de Mercado Pago
  para permitir la redirección tras el POST de inicio de pago; si se integra
  otra pasarela hay que añadir sus dominios. El checkout de Mercado Pago se abre
  en su propio dominio (fuera de nuestra CSP).
- La expiración de reservas web es perezosa (barrido al consultar, listar o
  abrir el croquis). Para garantizar liberación exacta sin tráfico conviene un
  cron/management command en producción.
- La venta web aún no implementa CAPTCHA ni verificación de DNI; el antiabuso
  se basa en honeypot, rate limiting y expiración corta del asiento.
- El boleto digital PDF y la consulta pública dependen del código de reserva
  como token (~ 40 bits): quien conozca el código puede descargar el PDF
  (con DNI enmascarado) o ver el estado; no hay envío por correo ni caducidad
  propia del enlace más allá del estado del pasaje. El QR es una URL de
  verificación online, no una firma criptográfica offline: sin conexión a la
  base de datos el personal no puede validarlo, y la verificación en puerta se
  hace desde la pantalla staff (no hay lector de cámara integrado; se usa un
  lector QR tipo teclado o ingreso manual del código/DNI). La anulación o
  postergación bloquea el abordaje porque el staff consulta el estado real en
  BD, pero el PDF ya descargado no se invalida físicamente.
