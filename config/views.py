"""
Vistas de error personalizadas para producción.
"""

from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt


@csrf_exempt
def bad_request(request, exception=None):
    """Error 400 - Bad Request"""
    return render(request, 'errors/400.html', status=400)


@csrf_exempt
def permission_denied(request, exception=None):
    """Error 403 - Forbidden"""
    return render(request, 'errors/403.html', status=403)


@csrf_exempt
def page_not_found(request, exception=None):
    """Error 404 - Not Found"""
    return render(request, 'errors/404.html', status=404)


@csrf_exempt
def server_error(request):
    """Error 500 - Internal Server Error"""
    return render(request, 'errors/500.html', status=500)
