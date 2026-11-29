"""Datos que necesitan todas las páginas (menú)."""
from .models import SolicitudCredito
from .permissions import es_admin_de_tienda


def solicitudes(request):
    """Cuántas inscripciones esperan al administrador de la tienda. Para los demás, siempre 0."""
    usuario = getattr(request, "user", None)
    if usuario is None or not es_admin_de_tienda(usuario):
        return {"es_admin_tienda": False, "solicitudes_por_revisar": 0}
    return {
        "es_admin_tienda": True,
        "solicitudes_por_revisar": SolicitudCredito.objects.filter(
            tienda_id=usuario.tienda_id, estado__in=SolicitudCredito.POR_REVISAR).count(),
    }
