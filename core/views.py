"""
Vistas de autenticación (login, logout) y gestión de tiendas usando el sistema nativo de Django.
"""
from django.shortcuts import render, redirect
from django.contrib.auth import authenticate, login as auth_login, logout as auth_logout
from django.contrib.auth import get_user_model
from django.contrib import messages
from django.urls import reverse_lazy
import secrets
from django.utils import timezone
from django.db import transaction
from django.views.generic import CreateView, ListView, UpdateView, DeleteView
import logging

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from sales_finances.permissions import AdministradorRequeridoMixin
from .models import Tienda
from .forms import TiendaForm, TiendaUpdateForm
from .validators import limpiar_email, validar_nombre_persona

logger = logging.getLogger(__name__)
User = get_user_model()


def login_view(request):
    """
    Login nativo de Django. GET muestra el formulario, POST valida credenciales.
    No existe registro público: las cuentas las crea el administrador.
    """
    if request.user.is_authenticated:
        return redirect('home')

    if request.method == 'POST':
        email = request.POST.get('email', '').strip()[:254]
        password = request.POST.get('password', '')[:128]
        recordar = request.POST.get('recordar')
        contexto = {'email_previo': email}

        if not email or not password:
            messages.error(request, 'Por favor completa correo y contraseña.')
            return render(request, 'sales_finances/login.html', contexto)

        # Se prueba el correo tal cual y en minúsculas (los correos se guardan en minúsculas).
        user = authenticate(request, username=email, password=password)
        if user is None and email != email.lower():
            user = authenticate(request, username=email.lower(), password=password)
        if user is not None:
            auth_login(request, user)
            if not recordar:
                # Sin marcar "Mantener la sesión": se cierra al cerrar el navegador.
                request.session.set_expiry(0)
            return redirect('home')
        else:
            # Mensaje único: no se dice si falló el correo o la contraseña.
            messages.error(request, 'Correo o contraseña incorrectos. Revisa los datos e inténtalo de nuevo.')
            return render(request, 'sales_finances/login.html', contexto)

    return render(request, 'sales_finances/login.html')


def logout_view(request):
    auth_logout(request)
    return redirect('login')


def home(request):
    return render(request, 'sales_finances/home.html')


def estado_cuenta_list(request):
    return render(request, 'sales_finances/estado_cuenta_list.html')


# Vistas para gestion de Tiendas (solo para administradores)
class TiendaCreateView(AdministradorRequeridoMixin, CreateView):
    model = Tienda
    form_class = TiendaForm
    template_name = "core/tienda_form.html"
    success_url = reverse_lazy('core:tienda_credenciales_generadas')

    def form_valid(self, form):
        with transaction.atomic():
            response = super().form_valid(form)
            tienda = self.object
            email_admin = form.cleaned_data['email_admin']
            password_generada = secrets.token_urlsafe(8)
            admin_user = User.objects.create_user(
                email=email_admin,
                password=password_generada,
                first_name="Administrador",
                last_name=tienda.nombre,
                rol='ADMINISTRADOR',
                tienda=tienda,
                is_staff=True,
            )
        self.request.session['password_generada_tienda'] = password_generada
        self.request.session['email_generado_tienda'] = email_admin
        return response


MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]


class TiendaListView(AdministradorRequeridoMixin, ListView):
    """Lista de tiendas como línea de tiempo: de la más reciente a la más antigua, agrupadas por mes."""
    model = Tienda
    template_name = "core/tienda_list.html"
    context_object_name = "tiendas"

    def get_queryset(self):
        return Tienda.objects.all().order_by('-fecha_creacion')

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        tiendas = list(contexto['tiendas'])

        # Se agrupan por mes de registro (ya vienen ordenadas de la más nueva a la más antigua).
        grupos = []
        for tienda in tiendas:
            fecha = timezone.localtime(tienda.fecha_creacion)
            etiqueta = f"{MESES[fecha.month - 1]} {fecha.year}"
            if not grupos or grupos[-1]['etiqueta'] != etiqueta:
                grupos.append({'etiqueta': etiqueta, 'tiendas': []})
            grupos[-1]['tiendas'].append(tienda)

        contexto['grupos'] = grupos
        contexto['total'] = len(tiendas)
        contexto['activas'] = sum(1 for t in tiendas if t.activo)
        contexto['inactivas'] = len(tiendas) - contexto['activas']
        return contexto


class TiendaUpdateView(AdministradorRequeridoMixin, UpdateView):
    model = Tienda
    form_class = TiendaUpdateForm
    template_name = "core/tienda_form.html"
    success_url = reverse_lazy('core:tienda_list')

    def form_valid(self, form):
        messages.success(self.request, 'Tienda actualizada exitosamente.')
        return super().form_valid(form)


class TiendaDeleteView(AdministradorRequeridoMixin, DeleteView):
    model = Tienda
    template_name = "core/tienda_confirm_delete.html"
    success_url = reverse_lazy('core:tienda_list')

    def post(self, request, *args, **kwargs):
        return self.delete(request, *args, **kwargs)

    def delete(self, request, *args, **kwargs):
        # Get the object to be deleted
        self.object = self.get_object()

        # Perform soft delete instead of hard delete
        self.object.activo = False
        self.object.save(update_fields=['activo'])  # Only update the activo field

        # Add success message
        messages.success(self.request, 'Tienda desactivada exitosamente (baja lógica).')

        # Redirect to success URL
        return redirect(self.get_success_url())


def tienda_credenciales_generadas(request):
    password = request.session.pop('password_generada_tienda', None)
    email = request.session.pop('email_generado_tienda', None)
    if not password:
        return redirect('core:tienda_list')
    return render(request, 'core/tienda_credenciales.html', {
        'email': email,
        'password': password,
    })