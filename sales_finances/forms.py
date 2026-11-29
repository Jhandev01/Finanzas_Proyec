"""Formularios de clientes. Cada campo lleva una ayuda corta que explica que se debe escribir."""
import re
from decimal import Decimal

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils import translation

from core.forms_base import MensajesEnEspanolMixin
from core.models import Tienda, Usuario
from core.validators import limpiar_email, solo_digitos, validar_celular, validar_dni, validar_nombre_persona

from .models import CAMPOS_CONDICIONES, Cliente, SolicitudCredito

# Clases Tailwind comunes a todos los campos (mismo estilo que el formulario de productos).
CLASES_CAMPO = (
    "w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm text-gray-900 "
    "placeholder-gray-400 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-200"
)


SOLO_DIGITOS = "this.value = this.value.replace(/\\D/g, '')"   # no deja escribir letras
RE_NOMBRE = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ][A-Za-zÁÉÍÓÚÜÑáéíóúüñ' .-]*$")


class _ClienteBaseForm(MensajesEnEspanolMixin, forms.ModelForm):
    """Campos y reglas comunes a 'Nuevo cliente' y 'Editar cliente'."""

    # Las tasas se escriben en PORCENTAJE (10 = 10 %) y se guardan como decimal (0.10).
    tasa_interes = forms.DecimalField(
        label="Tasa de interés anual (%)", min_value=Decimal("0.01"), max_value=Decimal("300"),
        decimal_places=4, max_digits=9,
        help_text="Tasa ANUAL que se cobra por financiar. Escríbela en porcentaje: 10 significa 10 % al año. "
                  "Con ella se calcula el interés de cada cuota.",
        widget=forms.NumberInput(attrs={"placeholder": "Ej.: 10", "step": "0.01", "min": "0.01", "max": "300"}),
        error_messages={"min_value": "La tasa debe ser mayor a 0 %%.", "max_value": "La tasa no puede superar 300 %%. Escríbela en porcentaje (10 = 10 %%)."},
    )
    tasa_moratoria = forms.DecimalField(
        label="Tasa moratoria anual (%)", min_value=Decimal("0.01"), max_value=Decimal("300"),
        decimal_places=4, max_digits=9,
        help_text="Tasa ANUAL adicional que se cobra por cada día de atraso, solo sobre lo vencido. "
                  "Escríbela en porcentaje: 15 significa 15 % al año.",
        widget=forms.NumberInput(attrs={"placeholder": "Ej.: 15", "step": "0.01", "min": "0.01", "max": "300"}),
        error_messages={"min_value": "La tasa debe ser mayor a 0 %%.", "max_value": "La tasa no puede superar 300 %%. Escríbela en porcentaje (15 = 15 %%)."},
    )

    # El sistema trabaja en soles (todas las pantallas muestran S/).
    moneda = forms.ChoiceField(
        label="Moneda", choices=[("PEN", "PEN – Soles")], initial="PEN",
        help_text="Moneda en la que se pacta el crédito.",
    )

    class Meta:
        model = Cliente
        fields = [
            "nombres", "apellidos", "documento", "telefono",
            "moneda", "limite_credito", "max_meses_credito",
            "tasa_interes", "tipo_tasa_interes", "capitalizacion",
            "tasa_moratoria", "tipo_tasa_moratoria",
            "dia_corte", "hora_corte", "dia_pago", "activo",
        ]
        labels = {
            "nombres": "Nombres",
            "apellidos": "Apellidos",
            "documento": "Documento (DNI)",
            "telefono": "Teléfono",
            "moneda": "Moneda",
            "limite_credito": "Límite de crédito",
            "max_meses_credito": "Máximo de cuotas",
            "tipo_tasa_interes": "Tipo de tasa de interés",
            "capitalizacion": "Capitalización de la tasa nominal",
            "tipo_tasa_moratoria": "Tipo de tasa moratoria",
            "dia_corte": "Día de corte",
            "hora_corte": "Hora de corte",
            "dia_pago": "Día de pago",
            "activo": "Cliente activo",
        }
        help_texts = {
            "nombres": "Nombres del cliente, tal como figura en su documento.",
            "apellidos": "Apellidos del cliente.",
            "documento": "DNI de 8 dígitos, solo números. No puede repetirse dentro de tu tienda.",
            "telefono": "Opcional. Celular de 9 dígitos que empiece con 9 (ej.: 945123678).",
            "moneda": "Moneda en la que se pacta el crédito (PEN = soles).",
            "limite_credito": "Monto máximo que puede deber a la vez. Una venta a crédito que lo supere será rechazada.",
            "max_meses_credito": "Cantidad máxima de cuotas mensuales que podrá elegir en una compra (1 a 36).",
            "tipo_tasa_interes": "Efectiva: ya incluye la capitalización. "
                                 "Nominal: debes indicar abajo cada cuánto se capitalizan los intereses.",
            "capitalizacion": "Cada cuánto se suman los intereses al capital. Solo corresponde cuando la tasa es nominal.",
            "tipo_tasa_moratoria": "Efectiva o nominal, igual que la tasa de interés.",
            "dia_corte": "Día del mes (1 a 31) en que se cierra el ciclo: las compras hechas hasta ese día "
                         "entran en el estado de cuenta de ese mes. Si el mes no tiene ese día, se usa el último.",
            "hora_corte": "Hora del día de corte en que se cierra el ciclo (ej.: 23:59). Una compra hecha "
                          "desde esa hora entra al ciclo siguiente.",
            "dia_pago": "Día del mes (1 a 31) límite para pagar. Pasada esa fecha, lo no pagado empieza a "
                        "generar mora.",
            "activo": "Un cliente inactivo no aparece en la lista ni al registrar ventas (baja lógica: no se borra).",
        }
        widgets = {
            "nombres": forms.TextInput(attrs={"placeholder": "Ej.: María"}),
            "apellidos": forms.TextInput(attrs={"placeholder": "Ej.: Torres Huamán"}),
            "documento": forms.TextInput(attrs={
                "placeholder": "Ej.: 45871236", "inputmode": "numeric", "maxlength": "8",
                "pattern": "[0-9]{8}", "title": "El DNI tiene 8 dígitos", "oninput": SOLO_DIGITOS}),
            "telefono": forms.TextInput(attrs={
                "placeholder": "Ej.: 945123678", "inputmode": "numeric", "maxlength": "9",
                "pattern": "9[0-9]{8}", "title": "Celular de 9 dígitos que empieza con 9", "oninput": SOLO_DIGITOS}),
            "limite_credito": forms.NumberInput(attrs={
                "placeholder": "Ej.: 1500.00", "step": "0.01", "min": "1", "max": "1000000", "data-dinero": "1"}),
            "max_meses_credito": forms.NumberInput(attrs={"placeholder": "Ej.: 6", "min": "1", "max": "36"}),
            "dia_corte": forms.NumberInput(attrs={"placeholder": "Ej.: 5", "min": "1", "max": "31"}),
            "hora_corte": forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
            "dia_pago": forms.NumberInput(attrs={"placeholder": "Ej.: 20", "min": "1", "max": "31"}),
        }

    def __init__(self, *args, tienda=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tienda = tienda
        # Al editar, mostrar las tasas guardadas (0.10) como porcentaje (10).
        if self.instance and self.instance.pk and not self.is_bound:
            for nombre in ("tasa_interes", "tasa_moratoria"):
                valor = getattr(self.instance, nombre)
                self.initial[nombre] = format((Decimal(valor) * 100).normalize(), "f")
        if "documento" in self.fields:      # el formulario de condiciones no incluye los datos personales
            self.fields["documento"].required = True
            # Django pone maxlength=30 (el del modelo) y pisa el del widget: se fuerza el correcto.
            self.fields["documento"].widget.attrs["maxlength"] = "8"
            self.fields["telefono"].widget.attrs["maxlength"] = "9"
        self.fields["hora_corte"].input_formats = ["%H:%M", "%H:%M:%S"]
        for nombre, campo in self.fields.items():
            if isinstance(campo.widget, forms.CheckboxInput):
                continue
            actuales = campo.widget.attrs.get("class", "")
            campo.widget.attrs["class"] = f"{actuales} {CLASES_CAMPO}".strip()

    # --- Tasas: porcentaje -> decimal ---
    def clean_tasa_interes(self):
        return (self.cleaned_data["tasa_interes"] / 100).quantize(Decimal("0.0000001"))

    def clean_tasa_moratoria(self):
        return (self.cleaned_data["tasa_moratoria"] / 100).quantize(Decimal("0.0000001"))

    # --- Validaciones ---
    # Las reglas de formato (DNI 8 dígitos, celular, nombres) viven en core/validators.py y se
    # aplican desde el modelo. Aquí solo se normaliza lo que se escribe antes de validar.
    def clean_nombres(self):
        valor = " ".join(self.cleaned_data["nombres"].split())
        validar_nombre_persona(valor)
        return valor

    def clean_apellidos(self):
        valor = " ".join(self.cleaned_data["apellidos"].split())
        validar_nombre_persona(valor)
        return valor

    def clean_telefono(self):
        valor = solo_digitos(self.cleaned_data.get("telefono", ""))   # "945 123-678" -> "945123678"
        if valor:
            validar_celular(valor)
        return valor

    def clean_limite_credito(self):
        valor = self.cleaned_data["limite_credito"]
        if valor <= 0:
            raise forms.ValidationError("El límite de crédito debe ser mayor a cero.")
        if valor > Decimal("1000000"):
            raise forms.ValidationError("El límite de crédito no puede superar S/ 1,000,000.00.")
        return valor.quantize(Decimal("0.01"))

    def clean_max_meses_credito(self):
        valor = self.cleaned_data["max_meses_credito"]
        if not 1 <= valor <= 36:
            raise forms.ValidationError("El máximo de cuotas debe estar entre 1 y 36.")
        return valor

    def _validar_dia(self, nombre):
        valor = self.cleaned_data[nombre]
        if not 1 <= valor <= 31:
            raise forms.ValidationError("Escribe un día del mes entre 1 y 31.")
        return valor

    def clean_dia_corte(self):
        return self._validar_dia("dia_corte")

    def clean_dia_pago(self):
        return self._validar_dia("dia_pago")

    def clean_documento(self):
        """unique_together (tienda, documento) no se valida solo porque 'tienda' no es campo del formulario."""
        documento = solo_digitos(self.cleaned_data.get("documento", ""))
        validar_dni(documento)
        if self.tienda is not None:
            repetido = Cliente.objects.filter(tienda=self.tienda, documento=documento)
            if self.instance.pk:
                repetido = repetido.exclude(pk=self.instance.pk)
            if repetido.exists():
                raise forms.ValidationError("Ya tienes un cliente registrado con este documento.")
        return documento


class ClienteForm(_ClienteBaseForm):
    """Nuevo cliente: ademas crea su cuenta de acceso."""

    email = forms.EmailField(
        label="Correo electrónico (para su acceso)",
        help_text="Con este correo el cliente entrará a «Mi cuenta». Se generará una contraseña "
                  "temporal que verás una sola vez al guardar.",
        widget=forms.EmailInput(attrs={"placeholder": "cliente@correo.com", "class": CLASES_CAMPO}),
    )

    def clean_email(self):
        email = limpiar_email(self.cleaned_data["email"])
        if Usuario.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Ya existe una cuenta con este correo electrónico.")
        return email


class ClienteUpdateForm(_ClienteBaseForm):
    """Editar cliente: sin correo (la cuenta de acceso ya existe)."""


# ---------------------------------------------------------------------------
# Inscripción de clientes (ver inscripcion.py)
# ---------------------------------------------------------------------------

class DatosSolicitudForm(MensajesEnEspanolMixin, forms.ModelForm):
    """Datos personales de quien se inscribe. También sirve para corregir una solicitud rechazada."""

    class Meta:
        model = SolicitudCredito
        fields = ["nombres", "apellidos", "documento", "telefono"]
        labels = {"documento": "Documento (DNI)", "telefono": "Celular"}
        help_texts = {
            "nombres": "Tus nombres, tal como figuran en tu DNI.",
            "apellidos": "Tus apellidos, tal como figuran en tu DNI.",
            "documento": "Los 8 dígitos de tu DNI. La tienda lo comprobará antes de darte crédito.",
            "telefono": "Celular de 9 dígitos que empiece con 9, para que la tienda pueda contactarte.",
        }
        widgets = {
            "nombres": forms.TextInput(attrs={"placeholder": "Ej.: María", "autocomplete": "given-name"}),
            "apellidos": forms.TextInput(attrs={"placeholder": "Ej.: Torres Huamán", "autocomplete": "family-name"}),
            "documento": forms.TextInput(attrs={
                "placeholder": "Ej.: 45871236", "inputmode": "numeric", "oninput": SOLO_DIGITOS}),
            "telefono": forms.TextInput(attrs={
                "placeholder": "Ej.: 945123678", "inputmode": "numeric", "oninput": SOLO_DIGITOS,
                "autocomplete": "tel-national"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["documento"].widget.attrs["maxlength"] = "8"
        self.fields["telefono"].widget.attrs["maxlength"] = "9"
        for campo in self.fields.values():
            if not isinstance(campo.widget, forms.CheckboxInput):
                campo.widget.attrs["class"] = CLASES_CAMPO

    def clean_nombres(self):
        return " ".join(self.cleaned_data["nombres"].split())

    def clean_apellidos(self):
        return " ".join(self.cleaned_data["apellidos"].split())

    def clean_documento(self):
        return solo_digitos(self.cleaned_data["documento"])

    def clean_telefono(self):
        return solo_digitos(self.cleaned_data["telefono"])


class RegistroForm(DatosSolicitudForm):
    """Inscripción: crea una cuenta de CLIENTE y su solicitud. No pide ni acepta rol o condiciones."""

    email = forms.EmailField(
        label="Correo electrónico", max_length=254,
        help_text="Será tu usuario para iniciar sesión. Cada correo sirve para una sola tienda.",
        widget=forms.EmailInput(attrs={"placeholder": "tu@correo.com", "autocomplete": "username"}))
    password1 = forms.CharField(
        label="Contraseña", strip=False, max_length=128,
        help_text="Mínimo 8 caracteres. No uses solo números, tu nombre ni una contraseña común.",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    password2 = forms.CharField(
        label="Repite la contraseña", strip=False, max_length=128,
        help_text="Escribe la misma contraseña para confirmarla.",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    acepta_datos = forms.BooleanField(
        label="Autorizo el uso de mis datos personales",
        help_text="La tienda que elegí y CrediLocal usarán mis datos para evaluar mi solicitud y, si acepto las "
                  "condiciones, administrar mi crédito (Ley N.° 29733, Ley de Protección de Datos Personales).")

    class Meta(DatosSolicitudForm.Meta):
        fields = ["tienda", *DatosSolicitudForm.Meta.fields]
        labels = {**DatosSolicitudForm.Meta.labels, "tienda": "Tienda"}
        help_texts = {
            **DatosSolicitudForm.Meta.help_texts,
            "tienda": "La tienda donde quieres comprar al crédito. Ella revisará tu solicitud.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tienda"].queryset = Tienda.objects.filter(activo=True)
        self.fields["tienda"].empty_label = "Elige una tienda"
        self.fields["acepta_datos"].error_messages["required"] = "Debes autorizar el uso de tus datos para inscribirte."

    def clean_email(self):
        email = limpiar_email(self.cleaned_data["email"])
        if Usuario.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Ya existe una cuenta con este correo electrónico.")
        return email

    def clean(self):
        datos = super().clean()
        clave = datos.get("password1")
        if clave:
            persona = Usuario(email=datos.get("email", ""), first_name=datos.get("nombres", ""),
                              last_name=datos.get("apellidos", ""))
            try:
                with translation.override("es"):
                    validate_password(clave, persona)
            except ValidationError as error:
                with translation.override("es"):
                    self.add_error("password1", [str(m) for m in error.messages])
        if clave and datos.get("password2") and clave != datos["password2"]:
            self.add_error("password2", "Las contraseñas no coinciden.")
        return datos


class CondicionesForm(_ClienteBaseForm):
    """Condiciones que fija la tienda: las mismas reglas que al registrar un cliente en persona."""

    class Meta(_ClienteBaseForm.Meta):
        fields = CAMPOS_CONDICIONES

    def __init__(self, *args, solicitud, **kwargs):
        if solicitud.version:      # ya tenía una propuesta: se muestra para poder cambiarla
            condiciones = solicitud.condiciones()
            for campo in ("tasa_interes", "tasa_moratoria"):
                condiciones[campo] = format((condiciones[campo] * 100).normalize(), "f")
            kwargs["initial"] = condiciones
        super().__init__(*args, **kwargs)


class RechazoForm(MensajesEnEspanolMixin, forms.Form):
    motivo = forms.CharField(
        label="Motivo del rechazo", min_length=5, max_length=255,
        help_text="El cliente leerá este motivo. Explícale qué debe corregir (de 5 a 255 caracteres).",
        widget=forms.Textarea(attrs={
            "rows": 2, "class": CLASES_CAMPO, "placeholder": "Ej.: El DNI no coincide con tus nombres."}))
