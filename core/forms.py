import re

from django import forms

from core.forms_base import MensajesEnEspanolMixin
from core.models import Usuario
from core.validators import limpiar_email, solo_digitos, validar_ruc, validar_telefono_tienda

from .models import Tienda

SOLO_DIGITOS = "this.value = this.value.replace(/\\D/g, '')"

CLASES_CAMPO = (
    "w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm text-gray-900 "
    "placeholder-gray-400 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-200"
)


class _TiendaBaseForm(MensajesEnEspanolMixin, forms.ModelForm):
    class Meta:
        model = Tienda
        fields = ["nombre", "ruc", "direccion", "telefono", "email", "activo"]
        labels = {
            "nombre": "Nombre de la tienda",
            "ruc": "RUC",
            "direccion": "Dirección",
            "telefono": "Teléfono",
            "email": "Correo de la tienda",
            "activo": "Tienda activa",
        }
        help_texts = {
            "nombre": "Nombre comercial con el que se identificará la tienda en el sistema.",
            "ruc": "11 dígitos, solo números (empieza con 10, 15, 17 o 20). Debe ser único: no puede repetirse entre tiendas.",
            "direccion": "Opcional. Dirección del local.",
            "telefono": "Opcional. Celular de 9 dígitos que empiece con 9, o fijo de Lima con 01 (ej.: 012345678).",
            "email": "Opcional. Correo de contacto de la tienda (no es el acceso del administrador).",
            "activo": "Desmárcala para dar de baja la tienda (no se borra, solo deja de estar activa).",
        }
        widgets = {
            "nombre": forms.TextInput(attrs={"placeholder": "Ej.: Bodega Los Pinos"}),
            "ruc": forms.TextInput(attrs={
                "placeholder": "Ej.: 20612345678", "maxlength": "11", "inputmode": "numeric",
                "pattern": "[0-9]{11}", "title": "El RUC tiene 11 dígitos", "oninput": SOLO_DIGITOS}),
            "direccion": forms.Textarea(attrs={"rows": 2, "placeholder": "Ej.: Av. Los Pinos 245, Lima"}),
            "telefono": forms.TextInput(attrs={
                "placeholder": "Ej.: 987654321", "inputmode": "numeric", "maxlength": "9",
                "title": "Celular de 9 dígitos (empieza con 9) o fijo con 01", "oninput": SOLO_DIGITOS}),
            "email": forms.EmailInput(attrs={"placeholder": "contacto@mitienda.pe"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Django pone el maxlength del modelo (20) y pisa el del widget: se fuerzan los correctos.
        self.fields["ruc"].widget.attrs["maxlength"] = "11"
        self.fields["telefono"].widget.attrs["maxlength"] = "9"
        for campo in self.fields.values():
            if isinstance(campo.widget, forms.CheckboxInput):
                continue
            actuales = campo.widget.attrs.get("class", "")
            campo.widget.attrs["class"] = f"{actuales} {CLASES_CAMPO}".strip()

    def clean_ruc(self):
        ruc = self.cleaned_data["ruc"].strip()
        validar_ruc(ruc)   # 11 dígitos, prefijo y dígito verificador (core/validators.py)
        return ruc

    def clean_nombre(self):
        nombre = " ".join(self.cleaned_data["nombre"].split())
        if len(nombre) < 2:
            raise forms.ValidationError("El nombre debe tener al menos 2 caracteres.")
        repetido = Tienda.objects.filter(nombre__iexact=nombre)
        if self.instance.pk:
            repetido = repetido.exclude(pk=self.instance.pk)
        if repetido.exists():
            raise forms.ValidationError("Ya existe una tienda con ese nombre.")
        return nombre

    def clean_telefono(self):
        valor = solo_digitos(self.cleaned_data.get("telefono", ""))
        if valor:
            validar_telefono_tienda(valor)
        return valor

    def clean_email(self):
        return limpiar_email(self.cleaned_data.get("email", ""))


class TiendaForm(_TiendaBaseForm):
    """Nueva tienda: ademas crea la cuenta del administrador de la tienda."""

    email_admin = forms.EmailField(
        label="Correo del administrador (para su acceso)",
        help_text="Con este correo entrará el dueño de la tienda. Se generará una contraseña "
                  "temporal que verás una sola vez al guardar.",
        widget=forms.EmailInput(attrs={"placeholder": "dueno@mitienda.pe", "class": CLASES_CAMPO}),
    )

    def clean_email_admin(self):
        email = limpiar_email(self.cleaned_data["email_admin"])
        if Usuario.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Ya existe una cuenta con este correo electrónico.")
        return email


class TiendaUpdateForm(_TiendaBaseForm):
    """Editar tienda: sin correo de administrador (la cuenta ya existe)."""
