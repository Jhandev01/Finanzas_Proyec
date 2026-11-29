"""Idioma del panel de administración de Django."""
from django.urls import reverse
from django.utils import translation


class AdminEnEspanolMiddleware:
    """
    Muestra /admin/ en español. El resto de la aplicación no cambia.

    Se usa "es-mx" porque mantiene el punto decimal (84.50). Con "es", los montos
    se mostrarían con coma (84,50).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith(reverse("admin:index")):
            return self.get_response(request)
        with translation.override("es-mx"):
            return self.get_response(request)
