"""
Configuración de settings dinámica según entorno.

Uso:
- Desarrollo:  DJANGO_ENV=development  (por defecto) -> config.settings.development
- Producción:  DJANGO_ENV=production                    -> config.settings.production
- Staging:     DJANGO_ENV=staging                       -> config.settings.staging
- Tests:       DJANGO_ENV=testing                       -> config.settings.testing

El módulo a importar siempre es `config.settings`.

Además carga automáticamente el archivo `.env` de la raíz (si existe) usando
python-dotenv. Las variables ya definidas en el entorno del proceso tienen
prioridad sobre las del archivo `.env`.
"""

import os
from pathlib import Path

_BASE_DIR = Path(__file__).resolve().parent.parent.parent

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - dotenv está en requirements.txt
    load_dotenv = None

if load_dotenv is not None:
    # .env base (desarrollo local)
    load_dotenv(_BASE_DIR / '.env')
    # Archivo específico del entorno, por ejemplo .env.production o .env.testing
    _env_name = os.environ.get('DJANGO_ENV', 'development').lower()
    for _candidate in (f'.env.{_env_name}', '.env.local'):
        _path = _BASE_DIR / _candidate
        if _path.exists():
            load_dotenv(_path)

ENV = os.environ.get('DJANGO_ENV', 'development').lower()

if ENV == 'production':
    from .production import *  # noqa: F401,F403
elif ENV == 'staging':
    from .staging import *  # noqa: F401,F403
elif ENV == 'testing':
    from .testing import *  # noqa: F401,F403
else:
    ENV = 'development'
    from .development import *  # noqa: F401,F403

# Marca de entorno disponible en settings y templates
DJANGO_ENV = ENV
APP_VERSION = os.environ.get('APP_VERSION', '1.0.0')
