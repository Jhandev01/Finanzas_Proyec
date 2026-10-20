"""
Validadores reutilizables (modelos, formularios y admin usan las MISMAS reglas).

- DNI:       exactamente 8 dígitos.
- Celular:   9 dígitos, empieza con 9 (se aceptan espacios y guiones al escribirlo).
- Teléfono de tienda: celular (9 dígitos con 9) o fijo de Lima (01 + 7 dígitos).
- RUC:       11 dígitos, prefijo 10/15/16/17/20 y dígito verificador (módulo 11 de la SUNAT).
- Nombres:   solo letras, espacios, apóstrofo, punto y guion.
"""
import re

from django.core.exceptions import ValidationError

PREFIJOS_RUC = ("10", "15", "16", "17", "20")
_PESOS_RUC = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
_RE_NOMBRE = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ][A-Za-zÁÉÍÓÚÜÑáéíóúüñ' .-]*$")


def solo_digitos(valor):
    """Quita espacios y guiones: '945 123-678' -> '945123678'."""
    return re.sub(r"[\s-]", "", str(valor or ""))


def digito_verificador_ruc(primeros_10):
    suma = sum(int(d) * p for d, p in zip(primeros_10, _PESOS_RUC))
    resto = 11 - (suma % 11)
    return {10: 0, 11: 1}.get(resto, resto)


def validar_dni(valor):
    if not re.fullmatch(r"\d{8}", solo_digitos(valor)):
        raise ValidationError("El DNI debe tener exactamente 8 dígitos numéricos.")


def validar_celular(valor):
    if not re.fullmatch(r"9\d{8}", solo_digitos(valor)):
        raise ValidationError("El celular debe tener 9 dígitos y empezar con 9 (ej.: 945123678).")


def validar_telefono_tienda(valor):
    if not re.fullmatch(r"(9\d{8}|01\d{7})", solo_digitos(valor)):
        raise ValidationError(
            "Escribe un celular de 9 dígitos que empiece con 9 (ej.: 987654321) "
            "o un fijo de Lima con 01 (ej.: 012345678)."
        )


def validar_ruc(valor):
    ruc = str(valor or "").strip()
    if not re.fullmatch(r"\d{11}", ruc):
        raise ValidationError("El RUC debe tener exactamente 11 dígitos numéricos.")
    if ruc[:2] not in PREFIJOS_RUC:
        raise ValidationError("El RUC debe empezar con 10, 15, 16, 17 o 20.")
    if digito_verificador_ruc(ruc[:10]) != int(ruc[10]):
        raise ValidationError("El RUC no es válido: el dígito verificador no coincide. Revisa los números.")


def validar_nombre_persona(valor):
    texto = " ".join(str(valor or "").split())
    if len(texto) < 2 or not _RE_NOMBRE.match(texto):
        raise ValidationError("Usa solo letras (mínimo 2). No se permiten números ni símbolos.")


def validar_texto_minimo(valor):
    if len(" ".join(str(valor or "").split())) < 2:
        raise ValidationError("Debe tener al menos 2 caracteres.")


def limpiar_email(valor):
    return str(valor or "").strip().lower()


# Mensajes en español para los validadores numéricos de Django (se usan en los modelos).
MSG_MIN = "El valor mínimo permitido es %(limit_value)s."
MSG_MAX = "El valor máximo permitido es %(limit_value)s."
MSG_TASA_MIN = "La tasa es demasiado baja (mínimo 0.01 %%)."
MSG_TASA_MAX = "La tasa supera el máximo de 300 %% (3.0 guardado como decimal). Corrígela: escribe el porcentaje, ej.: 10 para 10 %%."
