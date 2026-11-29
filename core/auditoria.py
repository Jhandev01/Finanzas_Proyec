"""
Bitácora de operaciones de CrediLocal.

Cómo funciona:
1. AuditoriaMiddleware recuerda, durante cada petición, quién la hace y desde qué IP.
2. Las señales de Django (inicio/cierre de sesión, guardar y eliminar modelos)
   crean un RegistroOperacion con esos datos.
3. Lo que se guarda fuera de una petición (por ejemplo, el comando generar_corte)
   queda a nombre de "Sistema".

El registro se escribe al confirmarse la transacción (transaction.on_commit): una venta
que falla y se revierte no deja una operación fantasma, y la descripción se arma con el
monto final de la venta.
"""
import contextvars

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save

_peticion_actual = contextvars.ContextVar("peticion_actual", default=None)

# Campos que el propio sistema actualiza al aplicar un pago o al iniciar sesión.
# Guardar solo estos campos no es una modificación hecha por el usuario:
# el pago y el inicio de sesión ya quedan registrados por separado.
CAMPOS_AUTOMATICOS = {
    "estado", "last_login", "monto_pagado", "interes_moratorio_pagado", "fecha_actualizacion",
    "password", "debe_cambiar_clave",      # core/claves.py lo registra con la acción "Contraseña"
}

# Modelos que se auditan: (app, modelo) -> nombre que se muestra en la bitácora.
MODELOS_AUDITADOS = {
    ("core", "Tienda"): "Tienda",
    ("core", "Usuario"): "Usuario",
    ("sales_finances", "Cliente"): "Cliente",
    ("sales_finances", "SolicitudCredito"): "Solicitud de crédito",
    ("catalog", "Producto"): "Producto",
    ("sales_finances", "Venta"): "Venta",
    ("sales_finances", "Pago"): "Pago",
    ("sales_finances", "Mora"): "Mora",
    ("sales_finances", "EstadoCuenta"): "Estado de cuenta",
}

# La mora y los listados los calcula el sistema, aunque se actualicen al abrir una pantalla.
DEL_SISTEMA = {"Mora", "EstadoCuenta"}

# Estos registros no se editan a mano; solo interesa cuando se crean.
SOLO_ALTA = {"Pago", "Mora", "EstadoCuenta"}


class AuditoriaMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _peticion_actual.set(request)
        try:
            return self.get_response(request)
        finally:
            _peticion_actual.reset(token)


def _ip(request):
    if request is None:
        return None
    return request.META.get("REMOTE_ADDR") or None


def registrar(accion, descripcion, *, usuario=None, usuario_email="", tienda=None,
              entidad="", objeto_id="", request=None, texto=None, del_sistema=False):
    """
    Agrega una entrada a la bitácora cuando la transacción se confirma.
    `texto` es opcional: una función que arma la descripción en ese momento.
    Con `del_sistema`, queda a nombre de "Sistema" y no de quien abrió la pantalla.
    """
    from .models import RegistroOperacion

    request = None if del_sistema else (request or _peticion_actual.get())
    if usuario is None and request is not None:
        u = getattr(request, "user", None)
        if u is not None and u.is_authenticated:
            usuario = u
    if usuario is not None:
        usuario_email = usuario_email or usuario.email
        if tienda is None:
            tienda = getattr(usuario, "tienda", None)
    elif not usuario_email:
        usuario_email = "Sistema"
    ip = _ip(request)

    def _guardar():
        RegistroOperacion.objects.create(
            accion=accion,
            descripcion=str(texto() if texto else descripcion)[:255],
            usuario=usuario,
            usuario_email=usuario_email[:254],
            tienda=tienda,
            entidad=entidad,
            objeto_id=str(objeto_id or ""),
            ip=ip,
        )

    transaction.on_commit(_guardar)


# ---------------------------------------------------------------------------
# Sesiones
# ---------------------------------------------------------------------------

def _al_iniciar_sesion(sender, request, user, **kwargs):
    rol = user.get_rol_display() if hasattr(user, "get_rol_display") else ""
    registrar("LOGIN", f"Inicio de sesión · {rol}" if rol else "Inicio de sesión",
              usuario=user, request=request, entidad="Usuario", objeto_id=user.pk)


def _al_cerrar_sesion(sender, request, user, **kwargs):
    if user is not None:
        registrar("LOGOUT", "Cierre de sesión", usuario=user, request=request,
                  entidad="Usuario", objeto_id=user.pk)


def _al_fallar_login(sender, credentials, request=None, **kwargs):
    from .models import Usuario

    correo = str(credentials.get("username") or credentials.get("email") or "")[:254]
    # Si el correo es de una cuenta, el intento se asocia a su tienda. El autor queda vacío:
    # no se sabe quién lo hizo.
    cuenta = Usuario.objects.filter(email__iexact=correo).select_related("tienda").first() if correo else None
    registrar("LOGIN_FALLIDO", "Intento de acceso rechazado (datos incorrectos o acceso desactivado)",
              usuario_email=correo or "(sin correo)", tienda=cuenta.tienda if cuenta else None,
              request=request, entidad="Usuario")


# ---------------------------------------------------------------------------
# Altas, modificaciones y bajas
# ---------------------------------------------------------------------------

def _texto(instancia):
    """Descripción corta y legible de cada tipo de registro."""
    nombre = type(instancia).__name__
    if nombre == "Venta":
        return (f"Venta #{instancia.pk} a {instancia.cliente} · {instancia.get_tipo_pago_display()}"
                f" · {instancia.moneda} {instancia.monto_total}")
    if nombre == "Pago":
        return (f"Pago #{instancia.pk} de {instancia.cliente} · {instancia.moneda} {instancia.monto_pagado}"
                f" · {instancia.get_metodo_pago_display()}")
    if nombre == "Mora":
        return (f"Mora de {instancia.cliente} · {instancia.dias_mora} día(s) de atraso"
                f" · interés {instancia.interes_moratorio_calculado}")
    if nombre == "EstadoCuenta":
        return f"Estado de cuenta de {instancia.cliente} · corte {instancia.fecha_corte:%d/%m/%Y}"
    if nombre == "Usuario":
        return f"Usuario {instancia.email} · {instancia.get_rol_display()}"
    if nombre == "Tienda":
        return f"Tienda {instancia.nombre} · RUC {instancia.ruc}"
    if nombre == "Cliente":
        return f"Cliente {instancia} · doc. {instancia.documento}"
    if nombre == "SolicitudCredito":
        texto = f"Solicitud #{instancia.pk} de {instancia} · {instancia.get_estado_display()}"
        if instancia.estado == "RECHAZADA":
            return f"{texto}: {instancia.motivo_rechazo}"
        return f"{texto} (versión {instancia.version})" if instancia.version else texto
    if nombre == "Producto":
        return f"Producto {instancia.nombre}"
    return str(instancia)


def _tienda_de(instancia):
    if type(instancia).__name__ == "Tienda":
        return instancia
    tienda = getattr(instancia, "tienda", None)
    if tienda is None:
        tienda = getattr(getattr(instancia, "cliente", None), "tienda", None)
    return tienda


def _entidad(instancia):
    meta = instancia._meta
    return MODELOS_AUDITADOS.get((meta.app_label, meta.object_name), meta.object_name)


def _antes_de_guardar(sender, instance, raw=False, **kwargs):
    # Se recuerda si estaba activo para distinguir una baja lógica de una edición común.
    if raw or not instance.pk or not hasattr(instance, "activo"):
        return
    instance._activo_anterior = (
        sender.objects.filter(pk=instance.pk).values_list("activo", flat=True).first()
    )


def _despues_de_guardar(sender, instance, created, update_fields=None, raw=False, **kwargs):
    if raw:  # carga de datos iniciales (fixtures)
        return
    if not created and update_fields and set(update_fields) <= CAMPOS_AUTOMATICOS:
        return
    if not created and type(instance).__name__ in SOLO_ALTA:
        return

    if created:
        accion = "CREAR"
    elif getattr(instance, "_activo_anterior", None) is True and getattr(instance, "activo", None) is False:
        accion = "BAJA"
    else:
        accion = "EDITAR"

    # Quien se inscribe todavía no inició sesión: el autor de su cuenta es la propia persona.
    peticion = _peticion_actual.get()
    autor = None
    if created and type(instance).__name__ == "Usuario" and peticion is not None:
        if not getattr(peticion, "user", None) or not peticion.user.is_authenticated:
            autor = instance

    registrar(accion, "", usuario=autor, tienda=_tienda_de(instance), entidad=_entidad(instance),
              objeto_id=instance.pk, texto=lambda: _texto(instance),
              del_sistema=type(instance).__name__ in DEL_SISTEMA)


def _despues_de_eliminar(sender, instance, **kwargs):
    descripcion = _texto(instance)
    registrar("ELIMINAR", descripcion, tienda=_tienda_de(instance),
              entidad=_entidad(instance), objeto_id=instance.pk)


def conectar_senales():
    from django.apps import apps

    user_logged_in.connect(_al_iniciar_sesion, dispatch_uid="auditoria_login")
    user_logged_out.connect(_al_cerrar_sesion, dispatch_uid="auditoria_logout")
    user_login_failed.connect(_al_fallar_login, dispatch_uid="auditoria_login_fallido")

    for app_label, nombre in MODELOS_AUDITADOS:
        modelo = apps.get_model(app_label, nombre)
        uid = f"auditoria_{app_label}_{nombre}"
        pre_save.connect(_antes_de_guardar, sender=modelo, dispatch_uid=uid + "_pre")
        post_save.connect(_despues_de_guardar, sender=modelo, dispatch_uid=uid + "_post")
        post_delete.connect(_despues_de_eliminar, sender=modelo, dispatch_uid=uid + "_del")
