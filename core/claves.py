"""
Restablecer y cambiar contraseñas.

Quién restablece a quién:
  - el administrador de una tienda, a los CLIENTES de su tienda;
  - el administrador general, al PERSONAL de las tiendas (administradores, vendedores, etc.).
Nadie restablece la suya así: para eso está "Cambiar contraseña". Tampoco la de un
administrador general o superusuario.

La contraseña nueva es temporal: se muestra una sola vez y la persona debe cambiarla al
ingresar (CambioDeClaveMiddleware). En la base de datos solo se guarda cifrada.
"""
import secrets

from django import forms
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import translation
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables

from sales_finances.permissions import es_admin_de_tienda

from .auditoria import registrar
from .forms_base import MensajesEnEspanolMixin
from .models import Usuario

CAMPOS_CLAVE = ["password", "debe_cambiar_clave"]


def puede_restablecer(actor, objetivo):
    if actor.pk == objetivo.pk or objetivo.is_superuser or objetivo.rol == "ADMIN_SISTEMA":
        return False
    if objetivo.tienda_id is None:
        return False
    if objetivo.rol == "CLIENTE":
        return es_admin_de_tienda(actor) and actor.tienda_id == objetivo.tienda_id
    return actor.is_superuser or actor.rol == "ADMIN_SISTEMA"


@never_cache
@login_required
@sensitive_variables("temporal")
def restablecer_clave(request, usuario_id):
    objetivo = get_object_or_404(Usuario.objects.select_related("tienda"), pk=usuario_id)
    if not puede_restablecer(request.user, objetivo):
        raise Http404      # no se revela si la cuenta existe

    if objetivo.rol == "CLIENTE":
        volver = reverse("sales_finances:cliente_list")
    else:
        volver = reverse("core:tienda_update", args=[objetivo.tienda_id])

    temporal = None
    if request.method == "POST":
        temporal = secrets.token_urlsafe(9)
        with transaction.atomic():
            objetivo.set_password(temporal)      # también cierra sus sesiones abiertas
            objetivo.debe_cambiar_clave = True
            objetivo.save(update_fields=CAMPOS_CLAVE)
            registrar("CLAVE", f"Se restableció la contraseña de {objetivo.email}", usuario=request.user,
                      tienda=objetivo.tienda, entidad="Usuario", objeto_id=objetivo.pk)
    return render(request, "core/restablecer_clave.html", {
        "objetivo": objetivo, "clave_temporal": temporal, "volver": volver})


class CambiarClaveForm(MensajesEnEspanolMixin, PasswordChangeForm):
    """Pide la contraseña actual y aplica las mismas reglas que la inscripción, en español."""

    error_messages = {
        "password_incorrect": "La contraseña actual no es correcta.",
        "password_mismatch": "Las contraseñas no coinciden.",
    }

    def __init__(self, user, *args, **kwargs):
        super().__init__(user, *args, **kwargs)
        textos = {
            "old_password": ("Contraseña actual", "Si te dieron una contraseña temporal, escríbela aquí."),
            "new_password1": ("Contraseña nueva",
                              "Mínimo 8 caracteres. No uses solo números, tu nombre ni una contraseña común."),
            "new_password2": ("Repite la contraseña nueva", "Escribe la misma contraseña nueva para confirmarla."),
        }
        for nombre, (etiqueta, ayuda) in textos.items():
            campo = self.fields[nombre]
            campo.label, campo.help_text = etiqueta, ayuda
            campo.widget.attrs.update({
                "maxlength": "128",
                "class": "w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm text-gray-900 "
                         "focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-200"})

    def full_clean(self):
        with translation.override("es"):      # los mensajes de las reglas de contraseña son de Django
            super().full_clean()
            # Se convierten a texto aquí; si no, saldrían en el idioma activo al mostrar la página.
            for nombre, lista in list(self._errors.items()):
                self._errors[nombre] = self.error_class([str(e) for e in lista], renderer=self.renderer)

    def clean_new_password1(self):
        nueva = self.cleaned_data["new_password1"]
        if nueva and self.user.check_password(nueva):
            raise forms.ValidationError("La contraseña nueva debe ser distinta de la actual.")
        return nueva


@sensitive_post_parameters("old_password", "new_password1", "new_password2")
@never_cache
@login_required
def cambiar_clave(request):
    obligatorio = request.user.debe_cambiar_clave
    form = CambiarClaveForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            usuario = form.save(commit=False)
            usuario.debe_cambiar_clave = False
            usuario.save(update_fields=CAMPOS_CLAVE)
            registrar("CLAVE", "Cambió su propia contraseña", usuario=usuario,
                      entidad="Usuario", objeto_id=usuario.pk)
        update_session_auth_hash(request, usuario)      # mantiene esta sesión y cierra las demás
        messages.success(request, "Cambiaste tu contraseña.")
        return redirect("home")
    return render(request, "core/cambiar_clave.html", {"form": form, "obligatorio": obligatorio})


class CambioDeClaveMiddleware:
    """Con una contraseña temporal solo se puede cambiarla, ver la ayuda o cerrar sesión."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and request.user.debe_cambiar_clave:
            permitidas = {reverse("cambiar_clave"), reverse("logout"), reverse("ayuda")}
            if request.path not in permitidas:
                return redirect("cambiar_clave")
        return self.get_response(request)
