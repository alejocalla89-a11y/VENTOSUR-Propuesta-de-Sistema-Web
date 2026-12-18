# Guía de despliegue en producción (VPS Linux + Docker)

Esta guía describe paso a paso cómo desplegar **VentoSur** en un VPS Linux
(Ubuntu 22.04/24.04 LTS o Debian 12) con **Docker Compose, PostgreSQL 16,
Redis 7, Gunicorn, Nginx y HTTPS con Let's Encrypt**.

Tiempo estimado: 20–30 minutos.

---

## 1. Requisitos previos

- **VPS** con 2 GB de RAM y 2 vCPU como mínimo (recomendado 4 GB / 2 vCPU para
  compilar la imagen sin problemas; se recomienda añadir 2 GB de swap si solo
  tienes 2 GB de RAM).
- **Dominio** con registros DNS apuntando al VPS antes de emitir el SSL:
  - `A  ventosur.com      -> IP_DEL_VPS`
  - `A  www.ventosur.com  -> IP_DEL_VPS` (o un `CNAME` a `ventosur.com`)
- Puertos **22 (SSH), 80 y 443** abiertos en el firewall del proveedor.
- Acceso SSH con un usuario con permisos `sudo`.
- Correo para avisos de Let's Encrypt (puede ser `admin@tudominio.com`).

> Todos los comandos se ejecutan en el servidor vía SSH.

---

## 2. Preparar el servidor

### 2.1 Actualizar el sistema e instalar utilidades

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y git curl ca-certificates ufw
```

### 2.2 Firewall

```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
sudo ufw status
```

### 2.3 Memoria swap (recomendado en VPS de 2 GB)

```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

### 2.4 Instalar Docker Engine y el plugin Compose

```bash
# Repositorio oficial de Docker (Ubuntu)
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | \
  sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg

echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

# Permitir usar docker sin sudo (cierra sesión y vuelve a entrar después)
sudo usermod -aG docker "$USER"
newgrp docker
```

Verifica:

```bash
docker --version
docker compose version
docker run --rm hello-world
```

---

## 3. Obtener el código

```bash
sudo mkdir -p /opt/ventosur
sudo chown -R "$USER":"$USER" /opt/ventosur
git clone https://github.com/alejocalla89-a11y/VENTOSUR-Propuesta-de-Sistema-Web.git /opt/ventosur
cd /opt/ventosur
```

> Si usas un fork o repositorio privado, clona tu URL. Si es privado,
> configura una **deploy key** de solo lectura en GitHub.

---

## 4. Configurar `.env.prod`

```bash
cp .env.production.example .env.prod
chmod 600 .env.prod
nano .env.prod
```

Genera secretos fuertes y únicos:

```bash
# SECRET_KEY de Django
python3 -c "import secrets; print(secrets.token_urlsafe(50))"
# Contraseña PostgreSQL
openssl rand -base64 24
# Contraseña Redis
openssl rand -base64 24
```

Valores mínimos a completar:

| Variable | Ejemplo / notas |
|---|---|
| `DOMAIN` | `ventosur.com` (sin `https://` ni `www`) |
| `DJANGO_SECRET_KEY` | salida de `secrets.token_urlsafe(50)` |
| `ALLOWED_HOSTS` | `ventosur.com,www.ventosur.com` (también añade la IP si quieres probar por IP) |
| `ADMIN_URL` | p. ej. `panel-<aleatorio>/` (debe terminar en `/`) |
| `DB_NAME` / `DB_USER` | `ventosur` |
| `DB_PASSWORD` | `openssl rand -base64 24` |
| `REDIS_PASSWORD` | `openssl rand -base64 24` (se usa también para construir `REDIS_URL`) |
| `WEB_WORKERS` | `2 * vCPU + 1` (p. ej. `3` o `5`) |
| `CERTBOT_EMAIL` | tu correo para Let's Encrypt |
| `EMAIL_*` | opcional; si no defines `EMAIL_HOST_PASSWORD`, los correos van a consola |
| `CSRF_TRUSTED_ORIGINS` | opcional, p. ej. `https://ventosur.com,https://www.ventosur.com` |
| `SENTRY_DSN` | opcional |
| `APP_VERSION` | `1.0.0` |
| `RESERVA_PASAJE_MINUTOS` | opcional; minutos que el asiento queda reservado (por defecto `30`) |
| `VENTA_ONLINE_MINUTOS_ANTELACION` | opcional; antelación mínima para publicar/reservar una salida (por defecto `30`) |
| `VENTA_ONLINE_MAX_RESERVAS_POR_HORA` | opcional; intentos de reserva por IP/hora en Django (`0` desactiva; por defecto `10`) |
| `PAGOS_PROVIDER` | `ninguno` (sin pago online: solo reserva y pago en taquilla) o `mercadopago` (Checkout Pro). `simulado` solo se permite en desarrollo/tests y el arranque lo bloquea en producción |
| `PAGOS_MONEDA` | opcional; moneda ISO 4217 de los pagos (por defecto `PEN`) |
| `MERCADOPAGO_ACCESS_TOKEN` | obligatorio si `PAGOS_PROVIDER=mercadopago`; access token de Mercado Pago (producción empieza por `APP-`, pruebas por `TEST-`) |
| `MERCADOPAGO_WEBHOOK_SECRET` | obligatorio si `PAGOS_PROVIDER=mercadopago`; secreto de firma del webhook configurado en Mercado Pago |
| `MERCADOPAGO_TIMEOUT` | opcional; timeout en segundos de las llamadas a la API de Mercado Pago (por defecto `15`) |

> **Importante:** no uses `#` dentro de valores del `.env.prod` sin comillas y
> evita caracteres que rompan URLs (en `DB_PASSWORD`/`REDIS_PASSWORD` usa
> `openssl rand -hex 24`, que solo tiene `[0-9a-f]`, si quieres cero problemas
> de escapado en `REDIS_URL`).

> **ADMIN_URL y Nginx:** la plantilla de Nginx aplica rate limiting a
> `/admin/`. Si cambias `ADMIN_URL`, actualiza también la `location /admin/`
> de `docker/nginx/prod.conf` para que el rate limit siga aplicándose.
> La URL `/admin/` seguirá devolviendo 404 (no expone nada).

### 4.1 Activar pagos online con Mercado Pago (opcional)

La venta online funciona sin pasarela con `PAGOS_PROVIDER=ninguno`: el pasajero
reserva y confirma pagando en taquilla. Para cobrar en línea:

1. **Crear la aplicación** en el panel de desarrolladores de Mercado Pago y
   obtener el **Access Token** de producción (empieza por `APP-`) y, para
   pruebas, las credenciales de prueba (`TEST-`).
2. **Configurar el webhook** en Mercado Pago apuntando a
   `https://<DOMAIN>/online/pagos/webhook/` con el evento **Pagos**
   (`payment`). Copiar el **secreto de firma** que muestra el panel.
3. **Editar `.env.prod`** (sin comentarios en la misma línea del valor):

   ```dotenv
   PAGOS_PROVIDER=mercadopago
   PAGOS_MONEDA=PEN
   MERCADOPAGO_ACCESS_TOKEN=APP-...
   MERCADOPAGO_WEBHOOK_SECRET=...
   MERCADOPAGO_TIMEOUT=15
   ```

4. **Redesplegar** con `bash scripts/deploy.sh`. El arranque falla de inmediato
   si falta el token o el secreto (`production.py` valida `PAGOS_PROVIDER` y no
   permite `simulado`). El contenedor `web` necesita salida HTTPS al dominio
   `api.mercadopago.com` (puerto 443).
5. **Probar en sandbox** antes de abrir la venta real:
   - Con un token `TEST-` la aplicación usa `sandbox_init_point` y tarjetas de
     prueba de Mercado Pago. Para recibir webhooks en pruebas, el dominio debe
     ser accesible por HTTPS (staging o túnel).
   - Hacer una reserva web, pagar y comprobar:
     - el retorno redirige a `/online/reserva/<codigo>/` con el boleto
       confirmado y el badge **Pagado en línea**;
     - el webhook responde `200` (`ok`) y en el panel de Mercado Pago figura
       como entregado;
     - el pasaje queda `VENDIDO` con `fecha_limite_reserva=None`, visible en
       `/pasajes/lista/?canal=WEB`;
     - `/auditoria/?accion=PAGO_INICIADO`, `PAGO_CONFIRMADO` registran el pago
       con `usuario_username='venta-web'` o `'pasarela'`.
   - Probar también un pago rechazado (la reserva sigue `RESERVADO` y se puede
     reintentar) y el caso de pago tardío con la reserva vencida: debe quedar
     `REEMBOLSO_PENDIENTE` (badge **Reembolso pendiente** y `PAGO_OBSERVADO` en
     auditoría), nunca revivir la reserva.
6. **CSP:** `docker/nginx/prod.conf` permite en `form-action` los dominios
   `*.mercadopago.com.pe` y `*.mercadopago.com` para que el navegador no
   bloquee la redirección desde el POST de inicio de pago. Si cambias de
   pasarela, actualiza esa directiva.

> Si prefieres no usar la pasarela, deja `PAGOS_PROVIDER=ninguno` y el botón de
> pago no se mostrará; las reservas se confirman en taquilla como antes.

### 4.2 Verificar boleto PDF y abordaje tras el despliegue

El Paso 4 no añade variables de entorno ni dependencias nuevas: usa `qrcode` y
`reportlab` ya presentes en `requirements.txt`. Las migraciones nuevas
(`pasajes.0004_pasaje_abordado_por_pasaje_fecha_abordaje` y
`auditoria.0004_alter_auditlog_accion`) se aplican solas en el arranque del
contenedor `web` (o manualmente con `python manage.py migrate`). Comprobar en
producción:

1. Crear o usar un boleto web **`VENDIDO`** (pagado en línea o confirmado en
   taquilla) y abrir `/online/reserva/<codigo>/`: debe mostrar **Descargar
   boleto PDF** y el PDF debe abrir con su QR. Un boleto `RESERVADO` o `ANULADO`
   no debe ofrecer la descarga (y `/pdf/` debe devolver 404).
2. Iniciar sesión con un usuario `BOLETERO` y abrir **Pasajes → Verificar /
   Abordaje** (`/pasajes/abordaje/`): probar búsqueda por código, pegando la URL
   del QR y por DNI; registrar el abordaje de un boleto de prueba y comprobar
   que el segundo intento se rechaza con "ya fue registrado".
3. Revisar `/pasajes/lista/?canal=WEB` (badge **Abordado**) y
   `/pasajes/manifiesto/<salida_id>/` (columna y resumen de abordaje).
4. Como `ADMIN`, revisar `/auditoria/?accion=ABORDAJE`, revertir el abordaje de
   prueba si se hizo sobre datos reales y comprobar que queda
   `REVERTIR_ABORDAJE` con el usuario anterior.
5. Confirmar que Nginx aplica la zona `boletos` (`15 r/m`, ráfaga 5) a
   `/online/reserva/<codigo>/pdf/`; si personalizaste `docker/nginx/prod.conf`,
   mantén esa `location` antes de `/online/`.

---

## 5. Emitir el certificado SSL (primera vez)

Con el DNS ya propagado (compruébalo con `dig +short ventosur.com`):

```bash
cd /opt/ventosur
bash scripts/init-ssl.sh
```

El script:

1. Levanta un Nginx temporal en el puerto 80 que solo responde al challenge
   ACME de Let's Encrypt.
2. Ejecuta Certbot (`--webroot`) dentro de la red de Docker para solicitar el
   certificado para `DOMAIN` y `www.DOMAIN`.
3. Guarda los certificados en `docker/letsencrypt/live/<DOMAIN>/`.
4. Detiene el Nginx temporal.

Requisitos: puerto 80 libre y DNS apuntando al servidor. Si falla, revisa
`docker logs ventosur_acme_bootstrap` (si seguía levantado) o ejecuta
`docker compose -f docker/docker-compose.prod.yml --env-file .env.prod --profile ssl run --rm certbot certificates`.

---

## 6. Desplegar

```bash
bash scripts/deploy.sh
```

Qué ocurre:

1. `docker compose build web` construye la imagen de producción (multi-stage,
   usuario no root, `collectstatic` en build).
2. `docker compose up -d` levanta `db`, `redis`, `web` y `nginx`.
3. El **entrypoint** de `web`:
   - espera a PostgreSQL (`wait_for_db`),
   - aplica migraciones (`migrate --noinput`),
   - recolecta estáticos (`collectstatic --noinput --clear`),
   - arranca Gunicorn con el número de workers configurado.
4. El script espera a que `http://127.0.0.1:8000/health/` responda `200` y
   muestra el estado de los contenedores.

Verificación:

```bash
curl -I https://ventosur.com/            # 200/302 y cabeceras de seguridad
curl -s https://ventosur.com/health/ | jq
docker compose -f docker/docker-compose.prod.yml --env-file .env.prod ps
```

---

## 7. Crear el superusuario de administración

El sistema **no crea usuarios por defecto**. Crea tu administrador:

```bash
cd /opt/ventosur
docker compose -f docker/docker-compose.prod.yml --env-file .env.prod exec web \
  python manage.py shell -c "
from usuarios.models import Usuario
Usuario.objects.create_superuser(
    username='admin',
    email='admin@ventosur.com',
    password='UNA-CONTRASEÑA-LARGA-Y-UNICA',
    rol='ADMIN',
    first_name='Administrador',
    last_name='Sistema',
)
print('Superusuario creado')
"
```

Después entra en `https://ventosur.com/<ADMIN_URL>` (p. ej.
`https://ventosur.com/panel-xxxx/`) y crea el resto de usuarios desde la
sección **Usuarios** de la app o desde el Admin.

> Para datos de **demostración/staging** puedes arrancar con `RUN_SEED=True` en
> `.env.prod` una sola vez, y luego quitarlo. No lo uses en producción real.

---

## 8. Operación diaria

### 8.1 Renovación automática del certificado SSL

Let's Encrypt emite certificados de 90 días. Certbot solo renueva cuando faltan
menos de 30 días. Añade un cron diario que renueva y recarga Nginx:

```bash
mkdir -p /opt/ventosur/logs
crontab -e
```

```cron
15 3 * * * cd /opt/ventosur && bash scripts/renew-ssl.sh >> logs/ssl-renew.log 2>&1
```

Comprueba que las rutas de los certificados montados en Nginx
(`/etc/letsencrypt/live/<DOMAIN>/...`) coinciden con el `DOMAIN` del `.env.prod`.

### 8.2 Respaldos

```bash
bash scripts/backup.sh
```

Genera en `docker/backups/`:

- `db_<nombre>_AAAAMMDD_HHMMSS.sql.gz` — `pg_dump` comprimido de PostgreSQL.
- `media_AAAAMMDD_HHMMSS.tar.gz` — archivos de `/app/media`.

Retención local por defecto: 14 días (`BACKUP_RETENTION_DAYS`). **Copia los
respaldos fuera del servidor** (S3, Backblaze B2, `rsync` a otro equipo...).

Cron diario sugerido:

```cron
30 2 * * * cd /opt/ventosur && bash scripts/backup.sh >> logs/backup.log 2>&1
```

Prueba periódicamente la restauración en un entorno de staging:

```bash
bash scripts/restore.sh docker/backups/db_ventosur_AAAAMMDD_HHMMSS.sql.gz
docker compose -f docker/docker-compose.prod.yml --env-file .env.prod restart web
```

### 8.3 Actualizaciones de la aplicación

Flujo manual:

```bash
cd /opt/ventosur
bash scripts/deploy.sh --pull
```

Equivale a `git pull --ff-only`, reconstruir, recrear contenedores y verificar
el health check. El entrypoint aplica migraciones nuevas automáticamente.

Ver logs y estado:

```bash
docker compose -f docker/docker-compose.prod.yml --env-file .env.prod ps
docker compose -f docker/docker-compose.prod.yml --env-file .env.prod logs -f --tail=100 web
docker compose -f docker/docker-compose.prod.yml --env-file .env.prod logs --tail=100 nginx
```

Rollback rápido: `git checkout <commit-anterior>` y `bash scripts/deploy.sh`
(la base de datos no se revierte automáticamente; si una migración es
destructiva, restaura el respaldo previo).

### 8.4 Comandos útiles

| Tarea | Comando |
|---|---|
| Shell de Django | `docker compose -f docker/docker-compose.prod.yml --env-file .env.prod exec web python manage.py shell` |
| Migraciones manuales | `... exec web python manage.py migrate` |
| Collectstatic manual | `... exec web python manage.py collectstatic --noinput` |
| Consola PostgreSQL | `... exec db psql -U ventosur -d ventosur` |
| Consola Redis | `... exec redis redis-cli -a "$REDIS_PASSWORD"` |
| Ver health check | `curl -s https://ventosur.com/health/` |
| Ver certificados | `... --profile ssl run --rm certbot certificates` |

Para comodidad puedes exportar antes:

```bash
cd /opt/ventosur
export COMPOSE="docker compose -f docker/docker-compose.prod.yml --env-file .env.prod"
$COMPOSE ps
$COMPOSE logs -f web
```

---

## 9. Staging

Staging puede ser otro VPS (recomendado) con el mismo repositorio y su propio
`.env.staging` (`DJANGO_ENV=staging`, dominio `staging.ventosur.com`, base
de datos y Redis propios). El compose usa `name: ventosur`, por lo que en
servidores separados no hay conflicto; si compartes servidor, cambia `name:`,
los `container_name` y los puertos publicados.

```bash
ENV_FILE=.env.staging bash scripts/init-ssl.sh
ENV_FILE=.env.staging bash scripts/deploy.sh
```

El pipeline de GitHub Actions despliega automáticamente la rama `develop` en
staging usando `ENV_FILE=.env.staging bash scripts/deploy.sh --pull`.

---

## 10. CI/CD (GitHub Actions)

`.github/workflows/ci.yml` ejecuta en cada push/PR:

- **lint:** Ruff (linter y formato).
- **test:** `manage.py check`, migraciones pendientes y `pytest` con cobertura
  (`DJANGO_ENV=testing`).
- **security:** Bandit + `pip-audit`.
- **docker-build:** construye la imagen de producción y ejecuta
  `manage.py check --deploy` dentro.
- **deploy-staging:** push a `develop` → SSH al servidor de staging.
- **deploy-production:** push a `main` → SSH al servidor de producción
  (requiere aprobación manual si activas *required reviewers* en el
  Environment `production`).

Secrets/entornos a configurar en GitHub (Settings → Environments):

| Environment | Secretos |
|---|---|
| `staging` | `STAGING_HOST`, `STAGING_USER`, `STAGING_SSH_KEY`, `STAGING_URL` |
| `production` | `PROD_HOST`, `PROD_USER`, `PROD_SSH_KEY`, `PROD_URL` |

El usuario SSH debe tener acceso a `/opt/ventosur` y permiso para ejecutar
`docker` (grupo `docker`). `STAGING_URL` / `PROD_URL` deben ser la URL completa
base, p. ej. `https://ventosur.com`.

---

## 11. Solución de problemas

| Síntoma | Causa probable | Solución |
|---|---|---|
| `deploy.sh`: "no hay certificado SSL" | Falta `init-ssl.sh` o el dominio del `.env.prod` no coincide | Ejecuta `bash scripts/init-ssl.sh`; verifica que el certificado esté en `docker/letsencrypt/live/$DOMAIN/`. |
| Nginx no arranca: `cannot load certificate` | Certificado inexistente o ruta con `DOMAIN` incorrecto | Revisa `DOMAIN` en `.env.prod` y `docker compose ... logs nginx`. |
| Nginx: `host not found in upstream "web"` | El contenedor `web` no está sano | `docker compose ... logs web`; normalmente es un error de settings (variable obligatoria) o de conexión a BD. |
| Bucle de redirecciones HTTPS | Proxy sin `X-Forwarded-Proto` | Ya se envía en `docker/nginx/proxy_params` y se usa `SECURE_PROXY_SSL_HEADER` en `production.py`; no elimines esa cabecera. |
| Error CSRF 403 tras el login | Dominio no incluido en `ALLOWED_HOSTS` / `CSRF_TRUSTED_ORIGINS` | Añade el dominio a ambas variables (con `https://` en `CSRF_TRUSTED_ORIGINS`). |
| 502 Bad Gateway | Gunicorn caído, workers agotados o arrancando | Espera al health check; revisa `logs web` y `WEB_WORKERS`. |
| Estáticos 404 | Volumen `static_data` vacío o `collectstatic` falló | `docker compose ... exec web python manage.py collectstatic --noinput`; revisa logs del entrypoint. |
| `web` reiniciándose: `DJANGO_SECRET_KEY debe configurarse...` | Falta variable en `.env.prod` | Completa `.env.prod` y `bash scripts/deploy.sh`. |
| `DB_PASSWORD` incorrecto tras cambiar `.env.prod` | El volumen de PostgreSQL conserva la contraseña inicial | Restaura la contraseña anterior o cámbiala dentro de PostgreSQL (`ALTER USER ... PASSWORD ...`). |
| `init-ssl.sh` falla en el challenge | DNS aún no propaga, puerto 80 bloqueado o falta `www` | Verifica `dig +short dominio` y el firewall; el script reintenta solo con el dominio raíz si `www` falla (asegúrate de tener el registro `www`). |
| `redis-cli` con warning de contraseña | La contraseña se pasa por argumento | Es normal en el healthcheck; usa `REDISCLI_AUTH` si quieres evitar el aviso. |

Logs útiles:

```bash
cd /opt/ventosur
export COMPOSE="docker compose -f docker/docker-compose.prod.yml --env-file .env.prod"
$COMPOSE logs --tail=200 web db redis nginx
docker logs ventosur_nginx --tail=200
```

---

## 12. Checklist final de puesta en marcha

- [ ] DNS de `dominio` y `www` apuntando al VPS.
- [ ] Firewall: solo 22, 80 y 443 públicos (PostgreSQL y Redis no se exponen).
- [ ] `.env.prod` con `chmod 600`, secretos únicos y `DJANGO_DEBUG=False`.
- [ ] `bash scripts/init-ssl.sh` completado.
- [ ] `bash scripts/deploy.sh` completado y `/health/` devuelve `200`.
- [ ] Superusuario creado con contraseña fuerte y `ADMIN_URL` personalizada.
- [ ] Cron de `renew-ssl.sh` y `backup.sh` instalado y probado.
- [ ] Copia externa de respaldos configurada.
- [ ] `https://dominio` carga con candado válido, HSTS y CSP.
- [ ] `/` y `/online/` abren la tienda pública sin login; `/panel/` redirige a
      `/login/` (acceso exclusivo de personal) y el login lleva al panel interno.
- [ ] `PAGOS_PROVIDER` definido (`ninguno` o `mercadopago`); si es
      `mercadopago`, access token y secreto de webhook configurados, webhook
      registrado en Mercado Pago y compra de prueba en sandbox verificada
      (webhook `200`, pasaje `VENDIDO`, auditoría `PAGO_CONFIRMADO`).
- [ ] Boleto digital PDF y abordaje verificados: descarga PDF con QR de un boleto
      web `VENDIDO` (404 para no vendidos), búsqueda staff por código/URL del QR
      y DNI, registro de abordaje de prueba, bloqueo de duplicados, badge en
      lista/manifiesto y eventos `ABORDAJE` / `REVERTIR_ABORDAJE` en auditoría.
- [ ] Sentry (opcional) recibiendo eventos de prueba.
