from django import forms

from core.forms_base import MensajesEnEspanolMixin

from .models import Producto

# Clases Tailwind comunes a todos los campos del formulario.
# bg-white/text-gray-900 evitan que el navegador en modo oscuro pinte los campos de negro.
CLASES_CAMPO = (
    "w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm text-gray-900 "
    "placeholder-gray-400 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-200"
)


def _a_booleano(valor):
    return valor in (True, "True", "true", "1")


class ProductoForm(MensajesEnEspanolMixin, forms.ModelForm):
    # La URL de la imagen es obligatoria: con ella se muestra la foto del producto.
    url_imagen = forms.URLField(
        label="URL de la imagen",
        max_length=500,
        assume_scheme="https",
        help_text="Clic derecho sobre una imagen en internet → «Copiar dirección de imagen». "
                  "Debe ser un enlace directo (.jpg, .png o .webp).",
        widget=forms.URLInput(attrs={
            "placeholder": "https://ejemplo.com/imagen.jpg",
            # Alpine.js: conecta el campo con la vista previa del template
            "x-model": "url",
            "x-on:input": "error = false",
        }),
    )

    # En el modelo es un BooleanField; aquí se muestra como un selector Sí / No.
    activo = forms.TypedChoiceField(
        label="Activo",
        choices=((True, "Sí"), (False, "No")),
        coerce=_a_booleano,
        initial=True,
        help_text="Los productos inactivos no aparecen al registrar una venta.",
    )

    class Meta:
        model = Producto
        fields = [
            "nombre", "marca", "precio_contado", "precio_credito",
            "tipo_venta_permitida", "tipo_credito_permitido",
            "unidad_medida", "proveedor", "url_imagen", "descripcion", "activo",
        ]
        labels = {
            "nombre": "Nombre",
            "marca": "Marca",
            "precio_contado": "Precio contado",
            "precio_credito": "Precio crédito",
            "tipo_venta_permitida": "Tipo de venta",
            "tipo_credito_permitido": "Tipo de crédito",
            "unidad_medida": "Unidad de medida",
            "proveedor": "Proveedor",
            "descripcion": "Descripción",
        }
        help_texts = {
            "nombre": "Nombre con el que el cliente reconoce el producto o servicio.",
            "marca": "Marca del producto. Déjalo vacío si es un servicio.",
            "precio_contado": "Precio si el cliente paga en el momento.",
            "precio_credito": "Precio de lista cuando se vende al crédito.",
            "tipo_venta_permitida": "Si el producto se vende al contado, al crédito o de ambas formas.",
            "tipo_credito_permitido": "Pago único a fin de mes, en cuotas mensuales o ambos.",
            "unidad_medida": "Ej.: UNIDAD, KG, LITRO, SERVICIO.",
            "proveedor": "Opcional. Quién te vende este producto.",
            "descripcion": "Opcional. Detalles que ayuden a identificarlo.",
        }
        widgets = {
            "nombre": forms.TextInput(attrs={"placeholder": "Ingrese el nombre del producto"}),
            "marca": forms.TextInput(attrs={"placeholder": "Ingrese la marca"}),
            "precio_contado": forms.NumberInput(attrs={"placeholder": "Ej.: 24.50", "step": "0.01", "min": "0.01", "max": "99999.99", "data-dinero": "1"}),
            "precio_credito": forms.NumberInput(attrs={"placeholder": "Ej.: 26.00", "step": "0.01", "min": "0.01", "max": "99999.99", "data-dinero": "1"}),
            "unidad_medida": forms.TextInput(attrs={"placeholder": "UNIDAD"}),
            "proveedor": forms.TextInput(attrs={"placeholder": "Ingrese el proveedor"}),
            "descripcion": forms.Textarea(attrs={"rows": 3, "placeholder": "Descripción breve del producto"}),
        }

    def __init__(self, *args, tienda=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tienda = tienda
        for campo in self.fields.values():
            clases_actuales = campo.widget.attrs.get("class", "")
            campo.widget.attrs["class"] = f"{clases_actuales} {CLASES_CAMPO}".strip()

    def clean_nombre(self):
        nombre = " ".join(self.cleaned_data["nombre"].split())
        if len(nombre) < 2:
            raise forms.ValidationError("El nombre debe tener al menos 2 caracteres.")
        if self.tienda is not None:
            repetido = Producto.objects.filter(tienda=self.tienda, activo=True, nombre__iexact=nombre)
            if self.instance.pk:
                repetido = repetido.exclude(pk=self.instance.pk)
            if repetido.exists():
                raise forms.ValidationError("Ya tienes un producto activo con este nombre.")
        return nombre

    def clean_unidad_medida(self):
        unidad = self.cleaned_data["unidad_medida"].strip().upper()
        if not unidad:
            raise forms.ValidationError("Indica la unidad de medida (ej.: UNIDAD, KG, LITRO).")
        return unidad

    def _validar_precio(self, campo):
        valor = self.cleaned_data.get(campo)
        if valor is not None and valor > 99999.99:
            raise forms.ValidationError("El precio no puede superar S/ 99,999.99.")
        return valor

    def clean_precio_contado(self):
        return self._validar_precio("precio_contado")

    def clean_precio_credito(self):
        return self._validar_precio("precio_credito")

    # La regla "precio crédito >= precio contado" vive en Producto.clean() (catalog/models.py),
    # así se cumple en cualquier formulario o en el admin de Django.
