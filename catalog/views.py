from django.contrib import messages
from django.http import HttpResponseRedirect
from django.urls import reverse, reverse_lazy
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from sales_finances.permissions import StaffRequeridoMixin

from .forms import ProductoForm
from .models import Producto


class ProductosDeLaTiendaMixin:
    """Productos de la tienda del usuario logueado (aislamiento multi-tienda)."""

    def productos_de_la_tienda(self):
        return Producto.objects.filter(tienda=self.request.user.tienda).order_by("-activo", "nombre")


class ProductoListView(StaffRequeridoMixin, ProductosDeLaTiendaMixin, ListView):
    """Pantalla principal: lista de productos + formulario vacío para agregar uno nuevo."""

    template_name = "catalog/producto_list.html"
    context_object_name = "productos"

    def get_queryset(self):
        return self.productos_de_la_tienda()

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto["form"] = ProductoForm()
        contexto["form_action"] = reverse("catalog:producto_create")
        contexto["editando"] = False
        return contexto


class ProductoFormularioMixin(ProductosDeLaTiendaMixin):
    """
    Crear y editar usan la MISMA pantalla que la lista.
    Si el formulario tiene errores, se vuelve a mostrar la lista con los errores al lado.
    """

    model = Producto
    form_class = ProductoForm
    template_name = "catalog/producto_list.html"
    success_url = reverse_lazy("catalog:producto_list")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["tienda"] = self.request.user.tienda
        return kwargs

    def form_valid(self, form):
        form.instance.tienda = self.request.user.tienda
        messages.success(self.request, f"Producto «{form.instance.nombre}» guardado.")
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto["productos"] = self.productos_de_la_tienda()
        return contexto


class ProductoCreateView(StaffRequeridoMixin, ProductoFormularioMixin, CreateView):

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto["form_action"] = reverse("catalog:producto_create")
        contexto["editando"] = False
        return contexto


class ProductoUpdateView(StaffRequeridoMixin, ProductoFormularioMixin, UpdateView):

    def get_queryset(self):
        return self.productos_de_la_tienda()

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto["form_action"] = reverse("catalog:producto_update", args=[self.object.pk])
        contexto["editando"] = True
        return contexto


class ProductoDeleteView(StaffRequeridoMixin, ProductosDeLaTiendaMixin, DeleteView):
    """Baja lógica: el producto queda inactivo (tiene ventas asociadas con on_delete=PROTECT)."""

    model = Producto
    template_name = "catalog/producto_confirm_delete.html"
    success_url = reverse_lazy("catalog:producto_list")

    def get_queryset(self):
        return self.productos_de_la_tienda()

    # En esta versión de Django, DeleteView.post() llama a form_valid(), que borra de verdad.
    # Por eso se sobrescribe post() para hacer la baja lógica.
    def post(self, request, *args, **kwargs):
        return self.delete(request, *args, **kwargs)

    def delete(self, request, *args, **kwargs):
        self.object = self.get_object()
        self.object.activo = False
        self.object.save(update_fields=["activo"])
        messages.success(request, f"Producto «{self.object.nombre}» desactivado.")
        return HttpResponseRedirect(self.get_success_url())
