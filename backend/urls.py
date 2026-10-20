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
from django.urls import include, path
from core import views
from sales_finances import cobranza

urlpatterns = [
    path('', views.home, name='home'),
    path('admin/', admin.site.urls),
    path('ventas/', include('sales_finances.urls', namespace='sales_finances')),
    path('catalog/', include('catalog.urls', namespace='catalog')),
    path('core/', include('core.urls', namespace='core')),
    # Firebase Authentication API endpoints
    # Django auth URLs (for logout, password reset, etc.)
    # Authentication views
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    # Estado de cuenta list view
    path('estado-cuenta-lista/', cobranza.lista_estados_cuenta, name='estado_cuenta_list'),
]