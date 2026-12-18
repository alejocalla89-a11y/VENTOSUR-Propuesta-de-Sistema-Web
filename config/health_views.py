"""
Health check views para monitoreo y orquestación.
"""

import logging
import os

from django.conf import settings
from django.core.cache import cache
from django.db import connections
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt

logger = logging.getLogger('apps.health')


@never_cache
@csrf_exempt
def health_check(request):
    """
    Health check completo - verifica BD, cache, almacenamiento.
    Usado por load balancers para saber si la app está sana.
    """
    checks = {}
    overall_status = 'healthy'
    status_code = 200

    # 1. Base de datos
    try:
        db_conn = connections['default']
        db_conn.ensure_connection()
        with db_conn.cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.fetchone()
        checks['database'] = {'status': 'healthy', 'details': 'Connection OK'}
    except Exception:
        logger.exception('Health check: fallo de conexión a la base de datos')
        checks['database'] = {'status': 'unhealthy', 'details': 'Connection error'}
        overall_status = 'unhealthy'
        status_code = 503

    # 2. Cache (Redis)
    try:
        cache.set('health_check_test', 'ok', 10)
        result = cache.get('health_check_test')
        if result == 'ok':
            checks['cache'] = {'status': 'healthy', 'details': 'Redis OK'}
        else:
            checks['cache'] = {'status': 'degraded', 'details': 'Cache read/write mismatch'}
            if overall_status == 'healthy':
                overall_status = 'degraded'
    except Exception:
        logger.exception('Health check: fallo de cache')
        checks['cache'] = {'status': 'unhealthy', 'details': 'Cache error'}
        overall_status = 'unhealthy'
        status_code = 503

    # 3. Almacenamiento (escritura en media/)
    try:
        os.makedirs(settings.MEDIA_ROOT, exist_ok=True)
        test_file = os.path.join(settings.MEDIA_ROOT, '.health_check_test')
        with open(test_file, 'w') as f:
            f.write('ok')
        os.remove(test_file)
        checks['storage'] = {'status': 'healthy', 'details': 'Write/Read OK'}
    except Exception:
        logger.exception('Health check: fallo de almacenamiento')
        checks['storage'] = {'status': 'unhealthy', 'details': 'Storage error'}
        overall_status = 'unhealthy'
        status_code = 503

    # 4. Migraciones pendientes (opcional)
    try:
        from django.db.migrations.executor import MigrationExecutor

        executor = MigrationExecutor(connections['default'])
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
        if plan:
            checks['migrations'] = {'status': 'warning', 'details': f'{len(plan)} migraciones pendientes'}
            if overall_status == 'healthy':
                overall_status = 'degraded'
        else:
            checks['migrations'] = {'status': 'healthy', 'details': 'Sin migraciones pendientes'}
    except Exception:
        checks['migrations'] = {'status': 'unknown', 'details': 'No se pudo verificar'}

    response_data = {
        'status': overall_status,
        'version': getattr(settings, 'APP_VERSION', 'unknown'),
        'environment': getattr(settings, 'DJANGO_ENV', 'unknown'),
        'checks': checks,
    }

    return JsonResponse(response_data, status=status_code)


@never_cache
@csrf_exempt
def readiness_check(request):
    """
    Readiness check - ¿Está listo para recibir tráfico?
    Solo verifica BD y cache (rápido).
    """
    try:
        # DB
        connections['default'].ensure_connection()
        # Cache
        cache.set('readiness_test', 'ok', 5)
        cache.get('readiness_test')

        return JsonResponse(
            {
                'status': 'ready',
                'checks': {
                    'database': 'ok',
                    'cache': 'ok',
                },
            }
        )
    except Exception:
        logger.exception('Readiness check fallido')
        return JsonResponse({'status': 'not_ready'}, status=503)


@never_cache
@csrf_exempt
def liveness_check(request):
    """
    Liveness check - ¿Está viva la aplicación? (Kubernetes)
    Muy simple, solo que el proceso responda.
    """
    return JsonResponse({'status': 'alive'})
