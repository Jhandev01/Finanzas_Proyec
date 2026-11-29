"""
URL configuration for core app.
"""
from django.urls import path
from . import views

app_name = "core"

urlpatterns = [
    # Tienda management URLs
    path('tienda/nuevo/', views.TiendaCreateView.as_view(), name='tienda_create'),
    path('tienda/', views.TiendaListView.as_view(), name='tienda_list'),
    path('tienda/<int:pk>/editar/', views.TiendaUpdateView.as_view(), name='tienda_update'),
    path('tienda/<int:pk>/eliminar/', views.TiendaDeleteView.as_view(), name='tienda_delete'),
    path('tienda/credenciales-generadas/', views.tienda_credenciales_generadas, name='tienda_credenciales_generadas'),
    # Bitácora de operaciones (auditoría)
    path('bitacora/', views.BitacoraView.as_view(), name='bitacora'),
]