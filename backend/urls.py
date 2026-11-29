"""
URL configuration for backend project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add an URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add an URL to urlpatterns:  path('', views.home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add an URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.contrib.staticfiles.views import serve
from django.urls import include, path, re_path
from core import claves, views
from sales_finances import cobranza, inscripcion

urlpatterns = [
    path('', views.home, name='home'),
    path('admin/', admin.site.urls),
    path('ventas/', include('sales_finances.urls', namespace='sales_finances')),
    path('catalog/', include('catalog.urls', namespace='catalog')),
    path('core/', include('core.urls', namespace='core')),
    # Autenticación nativa de Django
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('cambiar-clave/', claves.cambiar_clave, name='cambiar_clave'),
    path('restablecer-clave/<int:usuario_id>/', claves.restablecer_clave, name='restablecer_clave'),
    # Inscripción pública: solo crea cuentas de cliente, pendientes de aprobación
    path('registro/', inscripcion.registro, name='registro'),
    # Ayuda y asistencia técnica
    path('ayuda/', views.ayuda, name='ayuda'),
    # Estado de cuenta list view
    path('estado-cuenta-lista/', cobranza.lista_estados_cuenta, name='estado_cuenta_list'),
    # Estilos de /admin/. Con DEBUG = False, runserver no los entrega por su cuenta.
    # Solo da acceso a las carpetas static/ de las aplicaciones. Es para el uso local del
    # proyecto: en un servidor público los debe entregar el servidor web o WhiteNoise.
    re_path(r'^static/(?P<path>.*)$', serve, {'insecure': True}),
]