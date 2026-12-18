---
trigger: always_on
---

# Convenciones del proyecto VentoSur (Django 4.2)

- **Identidad y marca:** El nombre oficial del sistema es **VentoSur** (no usar `TransJuliaca`). El prefijo actual de reservas web es `TJ-XXXXXXXX` y el de encomiendas es `ENC-AAAA-NNNN`.
- **Separación estricta público vs. staff:**
  - `templates/base_public.html` es solo para compradores/clientes (`/online/`, `/seguimiento/`, `/online/pagos/`). **Nunca** mostrar `Panel interno`, menú de usuario staff ni enlaces a `/login/` en la barra pública (ni siquiera cuando el usuario tiene sesión de personal activa).
  - `templates/base_public.html` **no** debe contener etiquetas `<svg>` (las pruebas de reservas vencidas verifican `'<svg' not in html` cuando no hay QR).
  - `templates/login.html` debe mantener `<meta name="robots" content="noindex, nofollow">` y no mostrar menú interno ni enlace a `/panel/`.
  - `templates/errors/500.html` debe mantenerse autocontenido (sin `{% url %}` ni `{% static %}`).
- **Plantillas:**
  - Plantillas globales/compartidas viven en `templates/` (`base.html`, `base_public.html`, `login.html`, `dashboard.html`, `seguimiento.html`, `errors/`).
  - Plantillas propias de cada app viven en `<app>/templates/<app>/` (`auditoria`, `encomiendas`, `finanzas`, `flota`, `pagos`, `pasajes`, `usuarios`, `venta_online`).
- **Estilos CSS (`static/css/`):**
  - `base.css`: estilos compartidos (usado por el panel interno y como base del sitio público).
  - `public.css`: identidad visual del sitio público (`body.public-site`).
  - `public-animations.css`: animaciones y microinteracciones del sitio público (con soporte `prefers-reduced-motion`).
  - `login.css`: estilos y animaciones exclusivas de `templates/login.html`.
- **Permisos y capa de servicios:**
  - Reutilizar las constantes y helpers de `usuarios/decorators.py` (`ROLES_GESTION`, `ROLES_PASAJES`, `ROLES_ENCOMIENDAS`, `ROLES_OPERATIVOS`, `tiene_rol`, `rol_requerido`) y en plantillas las banderas de `config/context_processors.py` (`PUEDE_PASAJES`, `PUEDE_ENCOMIENDAS`, `PUEDE_GESTION`, `ES_ADMIN`).
  - Mantener `views.py` enfocado en HTTP (validación de entrada, mensajes, redirecciones y render); colocar la lógica de negocio, cálculos y exportaciones en `<app>/services.py`.
- **Entorno y verificación (Docker):**
  - En Windows, Python/Django y las dependencias viven dentro del contenedor Docker (actualmente `transjuliaca_web_dev`, o `ventosur_web_dev` tras recrear con `docker/docker-compose.yml`).
  - Después de editar archivos en `static/`, ejecutar `python manage.py collectstatic --noinput --clear` dentro del contenedor.
  - Antes de hacer commit o push, ejecutar `ruff check` y `pytest` sobre los módulos modificados dentro del contenedor.
