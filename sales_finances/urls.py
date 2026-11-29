"""
sales_finances/urls.py
Incluir en config/urls.py con:
    path("ventas/", include("sales_finances.urls")),
"""
from django.urls import path
from . import inscripcion, pago_pos, panel_cliente, venta_pos, views

app_name = "sales_finances"

urlpatterns = [
    # Pantallas completas
    path("registrar-venta/", venta_pos.registrar_venta, name="registrar_venta"),
    path("registrar-venta/cotizar/", venta_pos.cotizar_venta, name="cotizar_venta"),
    path("registrar-venta/confirmar/", venta_pos.confirmar_venta, name="confirmar_venta"),
    path("registrar-pago/", pago_pos.registrar_pago, name="registrar_pago"),
    path("registrar-pago/resumen/", pago_pos.resumen_pago, name="resumen_pago"),
    path("registrar-pago/confirmar/", pago_pos.confirmar_pago, name="confirmar_pago"),
    path("estado-cuenta/<int:cliente_id>/", views.estado_cuenta, name="estado_cuenta"),
    path("mi-cuenta/", panel_cliente.dashboard_cliente, name="dashboard_cliente"),
    path("mi-cuenta/simular/", panel_cliente.simular_compra, name="simular_compra"),
    # Inscripción de clientes (la página pública está en /registro/)
    path("mi-solicitud/", inscripcion.mi_solicitud, name="mi_solicitud"),
    path("mi-solicitud/responder/", inscripcion.responder_condiciones, name="responder_condiciones"),
    path("solicitudes/", inscripcion.solicitud_list, name="solicitud_list"),
    path("solicitudes/<int:pk>/", inscripcion.solicitud_detalle, name="solicitud_detalle"),
    # CRUD Cliente
    path("cliente/nuevo/", views.ClienteCreateView.as_view(), name="cliente_create"),
    path("cliente/credenciales-generadas/", views.cliente_credenciales_generadas, name="cliente_credenciales_generadas"),
    path("cliente/", views.ClienteListView.as_view(), name="cliente_list"),
    path("cliente/<int:pk>/editar/", views.ClienteUpdateView.as_view(), name="cliente_update"),
    path("cliente/<int:pk>/eliminar/", views.ClienteDeleteView.as_view(), name="cliente_delete"),

    # Endpoints htmx (devuelven fragmentos HTML, no paginas completas)
    path("htmx/previsualizar-cuota/", views.previsualizar_cuota, name="previsualizar_cuota"),
    path("htmx/credito-disponible/", views.consultar_credito_disponible, name="consultar_credito_disponible"),
    path("htmx/previsualizar-imputacion/", views.previsualizar_imputacion, name="previsualizar_imputacion"),
]