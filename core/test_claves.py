"""
Pruebas del restablecimiento y cambio de contraseñas.

Ejecutar:  venv\\Scripts\\python.exe manage.py test
"""
from django.test import Client as Navegador
from django.test import TestCase
from django.urls import reverse

from core.models import RegistroOperacion, Usuario
from core.tests import CLAVE, crear_cliente, crear_tienda, crear_usuario

NUEVA = "OtraClave#2027"


class Base(TestCase):
    def setUp(self):
        self.a = crear_tienda("Bodega A", "20100070970")
        self.b = crear_tienda("Bodega B", "20131312955")
        self.sistema = crear_usuario("sistema@credilocal.pe", "ADMIN_SISTEMA")
        self.admin_a = crear_usuario("admin@a.pe", "ADMINISTRADOR", self.a)
        self.vendedor_a = crear_usuario("vendedor@a.pe", "VENDEDOR", self.a)
        self.cliente_a = crear_usuario("ana@a.pe", "CLIENTE", self.a)
        self.cliente_b = crear_usuario("luis@b.pe", "CLIENTE", self.b)
        self.perfil = crear_cliente(self.a, usuario=self.cliente_a)

    def restablecer(self, quien, objetivo):
        self.client.force_login(quien)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(reverse("restablecer_clave", args=[objetivo.pk]))
        objetivo.refresh_from_db()
        return r


class RestablecerTests(Base):
    def test_el_administrador_restablece_la_clave_de_su_cliente(self):
        r = self.restablecer(self.admin_a, self.cliente_a)
        clave = r.context["clave_temporal"]
        self.assertContains(r, clave)
        self.assertIn("no-store", r["Cache-Control"])         # el navegador no la guarda
        self.assertGreaterEqual(len(clave), 10)
        self.assertTrue(self.cliente_a.check_password(clave))
        self.assertFalse(self.cliente_a.check_password(CLAVE))
        self.assertTrue(self.cliente_a.debe_cambiar_clave)
        self.assertNotIn(clave, str(self.client.session.items()))

    def test_abrir_la_pagina_no_cambia_nada(self):
        self.client.force_login(self.admin_a)
        r = self.client.get(reverse("restablecer_clave", args=[self.cliente_a.pk]))
        self.assertContains(r, "ana@a.pe")
        self.cliente_a.refresh_from_db()
        self.assertTrue(self.cliente_a.check_password(CLAVE))

    def test_quien_puede_restablecer_a_quien(self):
        super_ = crear_usuario("super@credilocal.pe", "ADMINISTRADOR", self.a, is_superuser=True)
        otro_admin = crear_usuario("admin2@a.pe", "ADMINISTRADOR", self.a)
        permitido = [
            (self.admin_a, self.cliente_a),
            (self.sistema, self.admin_a),
            (self.sistema, self.vendedor_a),
            (super_, self.admin_a),
        ]
        prohibido = [
            (self.admin_a, self.cliente_b),        # cliente de otra tienda
            (self.admin_a, otro_admin),
            (self.admin_a, self.vendedor_a),
            (self.admin_a, self.sistema),
            (self.admin_a, super_),
            (self.admin_a, self.admin_a),          # para la propia se usa "Cambiar contraseña"
            (self.vendedor_a, self.cliente_a),
            (self.cliente_a, self.cliente_b),
            (self.sistema, self.cliente_a),        # a los clientes los atiende su tienda
            (self.sistema, super_),
            (super_, self.sistema),
        ]
        for quien, objetivo in prohibido:
            with self.subTest(prohibido=(quien.email, objetivo.email)):
                r = self.restablecer(quien, objetivo)
                self.assertEqual(r.status_code, 404)
                self.assertTrue(objetivo.check_password(CLAVE))
        for quien, objetivo in permitido:
            with self.subTest(permitido=(quien.email, objetivo.email)):
                self.assertEqual(self.restablecer(quien, objetivo).status_code, 200)
                self.assertFalse(objetivo.check_password(CLAVE))
                Usuario.objects.filter(pk=objetivo.pk).update(debe_cambiar_clave=False)

    def test_sin_sesion_pide_ingresar(self):
        r = self.client.post(reverse("restablecer_clave", args=[self.cliente_a.pk]))
        self.assertTrue(r["Location"].startswith(reverse("login")))
        self.cliente_a.refresh_from_db()
        self.assertTrue(self.cliente_a.check_password(CLAVE))

    def test_exige_el_token_csrf(self):
        navegador = Navegador(enforce_csrf_checks=True)
        navegador.force_login(self.admin_a)
        r = navegador.post(reverse("restablecer_clave", args=[self.cliente_a.pk]))
        self.assertEqual(r.status_code, 403)

    def test_cierra_las_sesiones_abiertas_de_esa_persona(self):
        otro = Navegador()
        otro.force_login(self.cliente_a)
        url = reverse("sales_finances:dashboard_cliente")
        self.assertEqual(otro.get(url).status_code, 200)
        self.restablecer(self.admin_a, self.cliente_a)
        self.assertTrue(otro.get(url)["Location"].startswith(reverse("login")))

    def test_queda_en_la_bitacora_sin_la_contrasena(self):
        clave = self.restablecer(self.admin_a, self.cliente_a).context["clave_temporal"]
        r = RegistroOperacion.objects.get(accion="CLAVE")
        self.assertEqual((r.usuario, r.tienda, r.objeto_id), (self.admin_a, self.a, str(self.cliente_a.pk)))
        self.assertIn("ana@a.pe", r.descripcion)
        self.assertNotIn(clave, r.descripcion)
        # No se duplica como "Modificación" del usuario.
        self.assertFalse(RegistroOperacion.objects.filter(accion="EDITAR", entidad="Usuario").exists())

    def test_los_enlaces_solo_los_ve_quien_puede_usarlos(self):
        enlace = reverse("restablecer_clave", args=[self.cliente_a.pk])
        for usuario, visible in ((self.admin_a, True), (self.vendedor_a, False)):
            self.client.force_login(usuario)
            r = self.client.get(reverse("sales_finances:cliente_list"))
            self.assertEqual(enlace in r.content.decode(), visible, usuario.email)
        self.client.force_login(self.sistema)
        r = self.client.get(reverse("core:tienda_update", args=[self.a.pk]))
        self.assertContains(r, reverse("restablecer_clave", args=[self.admin_a.pk]))
        self.assertContains(r, reverse("restablecer_clave", args=[self.vendedor_a.pk]))
        self.assertNotContains(r, enlace)


class CambioObligatorioTests(Base):
    def entrar_con_temporal(self):
        clave = self.restablecer(self.admin_a, self.cliente_a).context["clave_temporal"]
        self.client.logout()
        self.client.post(reverse("login"), {"email": "ana@a.pe", "password": clave})
        return clave

    def cambiar(self, actual, nueva=NUEVA, repetida=None):
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(reverse("cambiar_clave"), {
                "old_password": actual, "new_password1": nueva, "new_password2": repetida or nueva})
        self.cliente_a.refresh_from_db()
        return r

    def test_no_puede_usar_el_sistema_hasta_cambiar_la_temporal(self):
        clave = self.entrar_con_temporal()
        for nombre in ("home", "sales_finances:dashboard_cliente", "admin:index"):
            self.assertRedirects(self.client.get(reverse(nombre)), reverse("cambiar_clave"))
        r = self.client.post(reverse("sales_finances:responder_condiciones"), {"accion": "aceptar"})
        self.assertRedirects(r, reverse("cambiar_clave"))
        self.assertEqual(self.client.get(reverse("ayuda")).status_code, 200)

        self.assertRedirects(self.cambiar(clave), reverse("home"))
        self.assertTrue(self.cliente_a.check_password(NUEVA))
        self.assertFalse(self.cliente_a.debe_cambiar_clave)
        # Sigue con su sesión abierta y ya puede usar el sistema.
        self.assertEqual(self.client.get(reverse("sales_finances:dashboard_cliente")).status_code, 200)

    def test_la_nueva_debe_ser_valida_y_distinta_de_la_temporal(self):
        clave = self.entrar_con_temporal()
        casos = [("mala", NUEVA, NUEVA), (clave, "12345678", "12345678"), (clave, NUEVA, "no coincide"),
                 (clave, clave, clave)]
        for actual, nueva, repetida in casos:
            r = self.cambiar(actual, nueva, repetida)
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.context["form"].errors)
            self.assertTrue(self.cliente_a.debe_cambiar_clave)
        self.assertTrue(self.cliente_a.check_password(clave))

    def test_los_errores_y_la_ayuda_salen_en_espanol(self):
        clave = self.entrar_con_temporal()
        r = self.cambiar(clave, "12345678")
        texto = " ".join(e for lista in r.context["form"].errors.values() for e in lista)
        self.assertIn("contraseña", texto.lower())
        self.assertNotIn("password", texto.lower())
        for campo in r.context["form"]:
            self.assertTrue(campo.help_text, campo.name)

    def test_cualquiera_puede_cambiar_su_propia_clave_y_queda_registrado(self):
        self.client.force_login(self.cliente_a)
        self.assertContains(self.client.get(reverse("home")), reverse("cambiar_clave"))
        self.cambiar(CLAVE)
        self.assertTrue(self.cliente_a.check_password(NUEVA))
        r = RegistroOperacion.objects.get(accion="CLAVE")
        self.assertEqual(r.usuario, self.cliente_a)
        self.assertNotIn(NUEVA, r.descripcion)

    def test_las_cuentas_con_contrasena_generada_tambien_deben_cambiarla(self):
        self.client.force_login(self.sistema)
        self.client.post(reverse("core:tienda_create"), {
            "nombre": "Bodega Nueva", "ruc": "20100047218", "email_admin": "nuevo@c.pe", "activo": "on"})
        self.assertTrue(Usuario.objects.get(email="nuevo@c.pe").debe_cambiar_clave)
        self.client.force_login(self.admin_a)
        self.client.post(reverse("sales_finances:cliente_create"), {
            "nombres": "Luis", "apellidos": "Paz", "documento": "33334444", "email": "paz@a.pe", "moneda": "PEN",
            "limite_credito": "100", "max_meses_credito": "1", "tasa_interes": "10", "tipo_tasa_interes": "EFECTIVA",
            "capitalizacion": "DIARIA", "tasa_moratoria": "10", "tipo_tasa_moratoria": "EFECTIVA",
            "dia_corte": "20", "hora_corte": "23:59", "dia_pago": "26", "activo": "on"})
        self.assertTrue(Usuario.objects.get(email="paz@a.pe").debe_cambiar_clave)
        # Quien ya tenía cuenta no se ve afectado.
        self.assertFalse(Usuario.objects.get(email="admin@a.pe").debe_cambiar_clave)
