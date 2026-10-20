"""Mensajes de error en español para todos los formularios (sin tocar settings.py)."""
from django import forms
from django.core import validators as v


class MensajesEnEspanolMixin:
    """Poner PRIMERO en la herencia: class MiForm(MensajesEnEspanolMixin, forms.ModelForm)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            errores = campo.error_messages
            errores["required"] = "Este campo es obligatorio."
            if isinstance(campo, forms.EmailField):
                errores["invalid"] = "Escribe un correo válido (ej.: nombre@correo.com)."
            elif isinstance(campo, forms.URLField):
                errores["invalid"] = "Escribe un enlace válido que empiece con https://"
            elif isinstance(campo, (forms.DecimalField, forms.IntegerField, forms.FloatField)):
                errores["invalid"] = "Escribe un número válido."
                errores["max_digits"] = "Demasiadas cifras en total."
                errores["max_whole_digits"] = "Demasiadas cifras enteras."
                errores["max_decimal_places"] = "Usa como máximo 2 decimales."
            elif isinstance(campo, forms.TimeField):
                errores["invalid"] = "Escribe una hora válida (ej.: 18:30)."
            elif isinstance(campo, forms.ChoiceField):
                errores["invalid_choice"] = "Elige una opción válida de la lista."
            for validador in campo.validators:
                if isinstance(validador, v.MinValueValidator):
                    validador.message = "El valor mínimo permitido es %(limit_value)s."
                elif isinstance(validador, v.MaxValueValidator):
                    validador.message = "El valor máximo permitido es %(limit_value)s."
                elif isinstance(validador, v.MaxLengthValidator):
                    validador.message = "Máximo %(limit_value)s caracteres."
                elif isinstance(validador, v.MinLengthValidator):
                    validador.message = "Mínimo %(limit_value)s caracteres."
                elif isinstance(validador, v.EmailValidator):
                    validador.message = "Escribe un correo válido (ej.: nombre@correo.com)."
                elif isinstance(validador, v.URLValidator):
                    validador.message = "Escribe un enlace válido que empiece con https://"
            # Si el valor ya viene de un campo con validación propia, los mensajes de
            # min/max del campo (min_value/max_value) también se traducen:
            if hasattr(campo, "min_value") or hasattr(campo, "max_value"):
                errores.setdefault("min_value", "El valor mínimo permitido es %(limit_value)s.")
                errores.setdefault("max_value", "El valor máximo permitido es %(limit_value)s.")
