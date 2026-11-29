"""Inicio de sesión con correo y contraseña, que respeta la baja de las tiendas."""
from django.contrib.auth.backends import ModelBackend


def tienda_dada_de_baja(usuario):
    """True si el usuario pertenece a una tienda dada de baja (el administrador general no se bloquea)."""
    if usuario.is_superuser or usuario.rol == "ADMIN_SISTEMA":
        return False
    return usuario.tienda_id is not None and not usuario.tienda.activo


class TiendaActivaBackend(ModelBackend):
    """
    Si la tienda está dada de baja, sus usuarios (personal y clientes) no pueden entrar.

    Django consulta esta regla al iniciar sesión y también en CADA petición, así que la
    baja corta de inmediato las sesiones abiertas, en la aplicación y en /admin/.
    Al volver a dar de alta la tienda, sus usuarios entran con su misma contraseña.
    """

    def user_can_authenticate(self, user):
        return super().user_can_authenticate(user) and not tienda_dada_de_baja(user)
