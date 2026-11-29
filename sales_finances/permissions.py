from django.contrib import messages
from django.contrib.auth.decorators import user_passes_test
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.shortcuts import redirect
from django.urls import reverse_lazy
from functools import wraps


def _staff_sin_tienda(user):
    """True si es personal (no cliente) sin tienda asignada: no puede operar ventas, clientes ni productos."""
    return (user.is_authenticated
            and (user.is_superuser or getattr(user, 'rol', None) != 'CLIENTE')
            and getattr(user, 'tienda_id', None) is None)


def es_admin_de_tienda(user):
    """True solo para el administrador de una tienda (no para vendedores, gerentes ni el administrador general)."""
    return (user.is_authenticated and getattr(user, 'tienda_id', None) is not None
            and (user.is_superuser or getattr(user, 'rol', None) == 'ADMINISTRADOR'))


def _redirigir_no_admin(request):
    messages.error(request, "Solo el administrador de la tienda puede hacer esto.")
    return redirect('home')


def admin_tienda_requerido(view_func):
    """Vistas basadas en función, solo para el administrador de la tienda. Usar junto con login_required."""
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if request.user.is_authenticated and not es_admin_de_tienda(request.user):
            return _redirigir_no_admin(request)
        return view_func(request, *args, **kwargs)
    return _wrapped_view


def _redirigir_sin_tienda(request):
    messages.error(
        request,
        "Tu usuario no está asociado a ninguna tienda. Entra con el usuario administrador de una tienda "
        "(el administrador general solo gestiona tiendas)."
    )
    return redirect('core:tienda_list' if request.user.is_superuser else 'home')


def staff_requerido(view_func):
    """
    Decorador para vistas basadas en función.
    Solo permite acceso a usuarios autenticados cuyo rol no sea 'CLIENTE'.
    Los superusuarios siempre tienen acceso.
    Si el rol es CLIENTE, redirige a 'dashboard_cliente' con un mensaje de error.
    Debe usarse junto con login_required (o incluir la verificación de login).
    """
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_authenticated:
            # Dejar que login_required maneje la redirección al login
            return view_func(request, *args, **kwargs)
        if _staff_sin_tienda(request.user):
            return _redirigir_sin_tienda(request)
        if request.user.is_superuser:
            return view_func(request, *args, **kwargs)
        # Asumimos que el modelo Usuario tiene un campo 'rol'
        user_rol = getattr(request.user, 'rol', None)
        if user_rol == 'CLIENTE':
            messages.error(request, "No tienes permiso para acceder a esta sección. Dirígete a tu cuenta de cliente.")
            return redirect('sales_finances:dashboard_cliente')
        return view_func(request, *args, **kwargs)
    return _wrapped_view


def administrador_requerido(view_func):
    """
    Decorador para vistas basadas en función.
    Solo permite acceso a usuarios autenticados cuyo rol sea 'ADMIN_SISTEMA'.
    Los superusuarios siempre tienen acceso.
    """
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_authenticated:
            # Dejar que login_required maneje la redirección al login
            return view_func(request, *args, **kwargs)
        if request.user.is_superuser:
            return view_func(request, *args, **kwargs)
        # Asumimos que el modelo Usuario tiene un campo 'rol'
        user_rol = getattr(request.user, 'rol', None)
        if user_rol != 'ADMIN_SISTEMA':
            messages.error(request, "No tienes permiso para acceder a esta sección. Se requiere rol de Administrador del Sistema.")
            return redirect('sales_finances:dashboard_cliente')
        return view_func(request, *args, **kwargs)
    return _wrapped_view


class StaffRequeridoMixin(LoginRequiredMixin, UserPassesTestMixin):
    """
    Mixin para vistas basadas en clase.
    Igual que staff_requerido pero para CreateView/ListView/UpdateView/DeleteView.
    """
    def dispatch(self, request, *args, **kwargs):
        if _staff_sin_tienda(request.user):
            return _redirigir_sin_tienda(request)
        return super().dispatch(request, *args, **kwargs)

    def test_func(self):
        user = self.request.user
        if not user.is_authenticated:
            return False
        if user.is_superuser:
            return True
        user_rol = getattr(user, 'rol', None)
        return user_rol != 'CLIENTE'

    def handle_no_permission(self):
        # Si no está autenticado, LoginRequiredMixin redirige al login.
        # Si está autenticado pero es CLIENTE, redirigimos a dashboard_cliente con mensaje.
        if self.request.user.is_authenticated:
            messages.error(self.request, "No tienes permiso para acceder a esta sección. Dirígete a tu cuenta de cliente.")
            return redirect('sales_finances:dashboard_cliente')
        # De lo contrario, comportamiento padrão de LoginRequiredMixin (redirige al login)
        return super().handle_no_permission()


class AdminTiendaRequeridoMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Vistas basadas en clase, solo para el administrador de la tienda."""
    def test_func(self):
        return es_admin_de_tienda(self.request.user)

    def handle_no_permission(self):
        if self.request.user.is_authenticated:
            return _redirigir_no_admin(self.request)
        return super().handle_no_permission()


class AdministradorRequeridoMixin(LoginRequiredMixin, UserPassesTestMixin):
    """
    Mixin para vistas basadas en clase.
    Solo permite acceso a usuarios autenticados cuyo rol sea 'ADMIN_SISTEMA'.
    Los superusuarios siempre tienen acceso.
    """
    def test_func(self):
        user = self.request.user
        if not user.is_authenticated:
            return False
        if user.is_superuser:
            return True
        user_rol = getattr(user, 'rol', None)
        return user_rol == 'ADMIN_SISTEMA'

    def handle_no_permission(self):
        # Si no está autenticado, LoginRequiredMixin redirige al login.
        # Si está autenticado pero no es ADMINISTRADOR, redirigimos a dashboard_cliente con mensaje.
        if self.request.user.is_authenticated:
            messages.error(self.request, "No tienes permiso para acceder a esta sección. Se requiere rol de Administrador del Sistema.")
            return redirect('sales_finances:dashboard_cliente')
        # De lo contrario, comportamiento padrão de LoginRequiredMixin (redirige al login)
        return super().handle_no_permission()