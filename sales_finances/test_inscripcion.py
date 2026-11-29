"""
Pruebas de la inscripción de clientes (hito 2 y punto 3 del enunciado):

  el cliente se inscribe -> la tienda revisa y fija las condiciones ->
  el cliente las acepta -> recién entonces tiene crédito.

Ejecutar:  venv\\Scripts\\python.exe manage.py test
"""
import json
from decimal import Decimal as D

from django.test import TestCase
from django.urls import reverse

from catalog.models import Producto
from core.models import RegistroOperacion, Tienda, Usuario
from core.tests import CLAVE, crear_cliente, crear_tienda, crear_usuario
from sales_finances.models import Cliente, SolicitudCredito, Venta

CONDICIONES = {
    "moneda": "PEN", "limite_credito": "1500", "max_meses_credito": "6",
    "tasa_interes": "24", "tipo_tasa_interes": "EFECTIVA", "capitalizacion": "MENSUAL",
    "tasa_moratoria": "36", "tipo_tasa_moratoria": "EFECTIVA",
    "dia_corte": "20", "hora_corte": "18:00", "dia_pago": "26",
}


class Base(TestCase):
    def setUp(self):
        self.tienda = crear_tienda("Bodega A", "20100070970")
        self.otra = crear_tienda("Bodega B", "20131312955")
        self.admin = crear_usuario("admin@a.pe", "ADMINISTRADOR", self.tienda)
        self.admin_b = crear_usuario("admin@b.pe", "ADMINISTRADOR", self.otra)
        self.vendedor = crear_usuario("vendedor@a.pe", "VENDEDOR", self.tienda)

    def datos(self, **cambios):
        return {
            "tienda": self.tienda.pk, "nombres": "Rosa", "apellidos": "Quispe", "documento": "45678912",
            "telefono": "987654321", "email": "rosa@correo.pe", "password1": CLAVE, "password2": CLAVE,
            "acepta_datos": "on", **cambios,
        }

    def inscribir(self, **cambios):
        """Inscribe a una persona y deja su sesión abierta."""
        self.client.logout()
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(reverse("registro"), self.datos(**cambios))
        self.assertRedirects(r, reverse("sales_finances:mi_solicitud"))
        return SolicitudCredito.objects.latest("id")

    def revisar(self, solicitud, quien=None, **datos):
        self.client.force_login(quien or self.admin)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("sales_finances:solicitud_detalle", args=[solicitud.pk]), datos)

    def aprobar(self, solicitud, quien=None, **cambios):
        r = self.revisar(solicitud, quien, accion="aprobar", **{**CONDICIONES, **cambios})
        solicitud.refresh_from_db()
        return r

    def rechazar(self, solicitud, motivo="No pudimos confirmar tus datos."):
        r = self.revisar(solicitud, accion="rechazar", motivo=motivo)
        solicitud.refresh_from_db()
        return r

    def responder(self, solicitud, accion="aceptar", version=None):
        self.client.force_login(solicitud.usuario)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(reverse("sales_finances:responder_condiciones"), {
                "accion": accion, "version": solicitud.version if version is None else version})
        solicitud.refresh_from_db()
        return r


class RegistroTests(Base):
    def test_el_login_y_la_portada_llevan_a_la_inscripcion(self):
        for pagina in ("login", "home"):
            self.assertContains(self.client.get(reverse(pagina)), reverse("registro"))

    def test_inscripcion_crea_cuenta_de_cliente_y_solicitud_sin_credito(self):
        s = self.inscribir(email="ROSA@Correo.pe")
        self.assertEqual((s.estado, s.tienda, s.documento), ("PENDIENTE", self.tienda, "45678912"))
        self.assertIsNotNone(s.fecha_consentimiento)
        u = s.usuario
        self.assertEqual((u.email, u.rol, u.tienda), ("rosa@correo.pe", "CLIENTE", self.tienda))
        self.assertTrue(u.check_password(CLAVE))
        self.assertNotIn(CLAVE, u.password)
        self.assertEqual(Cliente.objects.count(), 0)      # inscribirse no es tener crédito

    def test_nadie_puede_elegir_su_rol_ni_sus_condiciones(self):
        s = self.inscribir(rol="ADMIN_SISTEMA", is_staff="1", is_superuser="1", estado="ACEPTADA",
                           limite_credito="99999", tasa_interes="1")
        self.assertEqual((s.usuario.rol, s.usuario.is_staff, s.usuario.is_superuser), ("CLIENTE", False, False))
        self.assertEqual((s.estado, s.limite_credito, s.tasa_interes), ("PENDIENTE", None, None))

    def test_validaciones(self):
        crear_usuario("existe@correo.pe", "CLIENTE", self.tienda)
        Tienda.objects.filter(pk=self.otra.pk).update(activo=False)
        casos = {
            "documento": {"documento": "123"},
            "telefono": {"telefono": "12345"},
            "nombres": {"nombres": "R0sa"},
            "email": {"email": "EXISTE@correo.pe"},
            "password2": {"password2": "otra"},
            "password1": {"password1": "12345678", "password2": "12345678"},
            "acepta_datos": {"acepta_datos": ""},
            "tienda": {"tienda": self.otra.pk},       # dada de baja
        }
        for campo, cambio in casos.items():
            with self.subTest(campo=campo):
                r = self.client.post(reverse("registro"), self.datos(**cambio))
                self.assertEqual(r.status_code, 200)
                self.assertIn(campo, r.context["form"].errors)
        self.assertEqual(SolicitudCredito.objects.count(), 0)
        self.assertFalse(Usuario.objects.filter(email="rosa@correo.pe").exists())

    def test_los_errores_de_contrasena_salen_en_espanol(self):
        r = self.client.post(reverse("registro"), self.datos(password1="12345678", password2="12345678"))
        self.assertIn("contraseña", " ".join(r.context["form"].errors["password1"]).lower())

    def test_solo_se_ofrecen_tiendas_activas(self):
        Tienda.objects.filter(pk=self.otra.pk).update(activo=False)
        r = self.client.get(reverse("registro"))
        self.assertContains(r, "Bodega A")
        self.assertNotContains(r, "Bodega B")

    def test_no_revela_si_el_dni_ya_es_cliente_de_la_tienda(self):
        crear_cliente(self.tienda, documento="45678912")
        self.assertEqual(self.inscribir().estado, "PENDIENTE")

    def test_quien_ya_inicio_sesion_no_crea_otra_cuenta(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("registro"), self.datos())
        self.assertRedirects(r, reverse("home"), fetch_redirect_response=False)
        self.assertEqual(SolicitudCredito.objects.count(), 0)

    def test_todos_los_campos_tienen_ayuda(self):
        r = self.client.get(reverse("registro"))
        for campo in r.context["form"]:
            self.assertTrue(campo.help_text, campo.name)


class PendienteSinCreditoTests(Base):
    def test_solo_ve_que_su_solicitud_esta_en_revision(self):
        self.inscribir()
        r = self.client.get(reverse("sales_finances:dashboard_cliente"))
        self.assertRedirects(r, reverse("sales_finances:mi_solicitud"))
        self.assertContains(self.client.get(reverse("sales_finances:mi_solicitud")), "en revisión")
        self.assertEqual(self.client.get(reverse("sales_finances:simular_compra")).status_code, 404)
        for nombre in ("sales_finances:cliente_list", "sales_finances:solicitud_list", "sales_finances:registrar_venta"):
            self.assertEqual(self.client.get(reverse(nombre)).status_code, 302, nombre)

    def test_la_tienda_no_puede_venderle_hasta_que_acepte(self):
        Producto.objects.create(tienda=self.tienda, nombre="Arroz", precio_contado="9", precio_credito="10")
        s = self.inscribir()
        for paso in (lambda: None, lambda: self.aprobar(s)):
            paso()
            self.client.force_login(self.admin)
            r = self.client.get(reverse("sales_finances:registrar_venta"))
            self.assertEqual(r.context["venta_datos"]["clientes"], [])
            self.assertEqual(Cliente.objects.count(), 0)

    def test_no_puede_aceptar_antes_de_que_la_tienda_apruebe(self):
        s = self.inscribir()
        self.responder(s)
        self.assertEqual((s.estado, Cliente.objects.count()), ("PENDIENTE", 0))


class RevisionDeLaTiendaTests(Base):
    def test_el_administrador_ve_solo_las_solicitudes_de_su_tienda(self):
        propia = self.inscribir()
        ajena = self.inscribir(tienda=self.otra.pk, nombres="Pedro", email="pedro@correo.pe", documento="11112222")
        self.client.force_login(self.admin)
        r = self.client.get(reverse("sales_finances:solicitud_list"))
        self.assertContains(r, "Rosa Quispe")
        self.assertNotContains(r, "Pedro Quispe")
        self.assertEqual(self.client.get(reverse("sales_finances:solicitud_detalle", args=[ajena.pk])).status_code, 404)
        self.assertEqual(self.aprobar(ajena).status_code, 404)
        self.assertEqual(ajena.estado, "PENDIENTE")
        self.assertEqual(propia.estado, "PENDIENTE")

    def test_el_menu_avisa_cuantas_solicitudes_hay_por_revisar(self):
        self.inscribir()
        for usuario, aviso in ((self.admin, 1), (self.admin_b, 0), (self.vendedor, 0)):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(reverse("ayuda")).context["solicitudes_por_revisar"], aviso, usuario.email)

    def test_solo_el_administrador_de_la_tienda_revisa(self):
        s = self.inscribir()
        sistema = crear_usuario("sistema@credilocal.pe", "ADMIN_SISTEMA")
        gerente = crear_usuario("gerente@a.pe", "GERENTE", self.tienda)
        for usuario in (self.vendedor, gerente, sistema, s.usuario):
            self.aprobar(s, quien=usuario)
            self.assertEqual(s.estado, "PENDIENTE", usuario.email)
            self.revisar(s, usuario, accion="rechazar", motivo="Motivo cualquiera")
            s.refresh_from_db()
            self.assertEqual(s.estado, "PENDIENTE", usuario.email)
        self.client.logout()
        r = self.client.get(reverse("sales_finances:solicitud_detalle", args=[s.pk]))
        self.assertTrue(r["Location"].startswith(reverse("login")))

    def test_aprobar_exige_todas_las_condiciones(self):
        s = self.inscribir()
        for campo in CONDICIONES:
            with self.subTest(campo=campo):
                r = self.aprobar(s, **{campo: ""})
                self.assertEqual(r.status_code, 200)
                self.assertIn(campo, r.context["form"].errors)
                self.assertEqual(s.estado, "PENDIENTE")

    def test_aprobar_guarda_las_condiciones_y_quien_las_fijo(self):
        s = self.inscribir()
        self.aprobar(s)
        self.assertEqual((s.estado, s.version, s.revisado_por), ("POR_ACEPTAR", 1, self.admin))
        self.assertEqual((s.limite_credito, s.tasa_interes, s.tasa_moratoria, s.dia_corte, s.dia_pago),
                         (D("1500"), D("0.24"), D("0.36"), 20, 26))
        # Al volver a abrir, las tasas se muestran en porcentaje (24) y no como decimal (0.24).
        r = self.client.get(reverse("sales_finances:solicitud_detalle", args=[s.pk]))
        self.assertEqual(D(r.context["form"]["tasa_interes"].value()), D("24"))

    def test_rechazar_exige_motivo_y_el_cliente_lo_ve(self):
        s = self.inscribir()
        self.rechazar(s, motivo="  ")
        self.assertEqual(s.estado, "PENDIENTE")
        self.rechazar(s, motivo="El DNI <b>no</b> coincide.")
        self.assertEqual(s.estado, "RECHAZADA")
        self.client.force_login(s.usuario)
        r = self.client.get(reverse("sales_finances:mi_solicitud"))
        self.assertContains(r, "El DNI &lt;b&gt;no&lt;/b&gt; coincide.")     # sin HTML inyectado

    def test_el_rechazado_corrige_sus_datos_y_la_vuelve_a_enviar(self):
        s = self.inscribir()
        self.rechazar(s)
        self.client.force_login(s.usuario)
        self.client.post(reverse("sales_finances:mi_solicitud"), {
            "nombres": "Rosa", "apellidos": "Quispe", "documento": "45678913", "telefono": "987654321",
            "tienda": self.otra.pk})
        s.refresh_from_db()
        self.assertEqual((s.estado, s.documento, s.motivo_rechazo), ("PENDIENTE", "45678913", ""))
        self.assertEqual(s.tienda, self.tienda)        # no puede cambiar de tienda

    def test_no_se_editan_los_datos_mientras_esta_en_revision(self):
        s = self.inscribir()
        self.client.post(reverse("sales_finances:mi_solicitud"), {
            "nombres": "Otra", "apellidos": "Persona", "documento": "99998888", "telefono": "987654321"})
        s.refresh_from_db()
        self.assertEqual(s.documento, "45678912")


class DniRepetidoTests(Base):
    def test_no_se_vincula_ni_se_aprueba_si_el_dni_ya_es_cliente(self):
        dueno = crear_usuario("dueno@correo.pe", "CLIENTE", self.tienda)
        existente = crear_cliente(self.tienda, documento="45678912", usuario=dueno)
        for activo in (True, False):      # también si ese cliente está dado de baja
            Cliente.objects.filter(pk=existente.pk).update(activo=activo)
            s = SolicitudCredito.objects.first() or self.inscribir()
            r = self.aprobar(s)
            self.assertEqual(s.estado, "PENDIENTE")
            self.assertContains(r, "ya está registrado")
        existente.refresh_from_db()
        self.assertEqual(existente.usuario, dueno)
        self.assertEqual(Cliente.objects.count(), 1)
        self.rechazar(s)
        self.assertEqual(s.estado, "RECHAZADA")

    def test_el_mismo_dni_en_otra_tienda_no_bloquea(self):
        crear_cliente(self.otra, documento="45678912")
        s = self.inscribir()
        self.aprobar(s)
        self.assertEqual(s.estado, "POR_ACEPTAR")

    def test_avisa_si_otra_solicitud_usa_el_mismo_dni(self):
        self.inscribir()
        s = self.inscribir(email="otra@correo.pe")
        self.client.force_login(self.admin)
        r = self.client.get(reverse("sales_finances:solicitud_detalle", args=[s.pk]))
        self.assertContains(r, "rosa@correo.pe")

    def test_si_el_dni_se_registra_antes_de_aceptar_vuelve_a_revision(self):
        s = self.inscribir()
        self.aprobar(s)
        crear_cliente(self.tienda, documento="45678912")
        self.responder(s)
        self.assertEqual((s.estado, Cliente.objects.count()), ("PENDIENTE", 1))
        self.assertFalse(Cliente.objects.filter(usuario=s.usuario).exists())


class AceptacionTests(Base):
    def test_el_cliente_ve_todas_las_condiciones_antes_de_aceptar(self):
        s = self.inscribir()
        self.aprobar(s, tipo_tasa_interes="NOMINAL", capitalizacion="QUINCENAL")
        self.client.force_login(s.usuario)
        r = self.client.get(reverse("sales_finances:mi_solicitud"))
        for texto in ("1500.00", "24 % nominal", "quincenal", "36 % efectiva", "Día 20", "18:00", "Día 26"):
            self.assertContains(r, texto)

    def test_proceso_completo_hasta_la_primera_venta(self):
        producto = Producto.objects.create(tienda=self.tienda, nombre="Arroz", precio_contado="9", precio_credito="10")
        s = self.inscribir()
        self.aprobar(s)
        r = self.responder(s)
        self.assertRedirects(r, reverse("sales_finances:dashboard_cliente"))
        self.assertEqual(s.estado, "ACEPTADA")
        self.assertIsNotNone(s.fecha_respuesta)

        c = Cliente.objects.get()
        self.assertEqual((c.usuario, c.tienda, c.documento, c.activo), (s.usuario, self.tienda, "45678912", True))
        for campo in CONDICIONES:
            self.assertEqual(getattr(c, campo), getattr(s, campo), campo)

        self.client.force_login(self.vendedor)
        r = self.client.post(reverse("sales_finances:confirmar_venta"), content_type="application/json", data=json.dumps(
            {"cliente": c.pk, "items": [{"id": producto.pk, "cantidad": 2}], "cuotas": 1}))
        self.assertTrue(r.json()["ok"], r.json())
        self.assertEqual(Venta.objects.get().tasa_interes_pactada, D("0.24"))

    def test_los_avisos_se_ven_en_la_pantalla_a_la_que_llegan(self):
        s = self.inscribir()
        self.aprobar(s)
        self.client.force_login(s.usuario)
        r = self.client.post(reverse("sales_finances:responder_condiciones"),
                             {"accion": "aceptar", "version": s.version}, follow=True)
        self.assertContains(r, "Tu crédito ya está activo")
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("login")), "Tu crédito ya está activo")
        self.client.force_login(self.vendedor)
        r = self.client.get(reverse("sales_finances:cliente_create"), follow=True)
        self.assertContains(r, "Solo el administrador de la tienda")

    def test_aceptar_dos_veces_crea_un_solo_cliente(self):
        s = self.inscribir()
        self.aprobar(s)
        self.responder(s)
        self.responder(s)
        self.assertEqual(Cliente.objects.count(), 1)

    def test_no_se_aceptan_condiciones_que_la_tienda_ya_cambio(self):
        s = self.inscribir()
        self.aprobar(s)
        self.aprobar(s, tasa_interes="90")
        self.assertEqual(s.version, 2)
        for version in (1, "", "abc"):
            self.responder(s, version=version)     # vio las condiciones anteriores
            self.assertEqual((s.estado, Cliente.objects.count()), ("POR_ACEPTAR", 0))
        self.responder(s, version=2)
        self.assertEqual(Cliente.objects.get().tasa_interes, D("0.90"))

    def test_si_no_acepta_la_tienda_puede_proponer_otras(self):
        s = self.inscribir()
        self.aprobar(s)
        self.responder(s, "no_aceptar")
        self.assertEqual((s.estado, Cliente.objects.count()), ("NO_ACEPTADA", 0))
        self.responder(s)                           # ya no puede aceptar esa propuesta
        self.assertEqual(s.estado, "NO_ACEPTADA")
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("ayuda")).context["solicitudes_por_revisar"], 1)
        self.aprobar(s, tasa_interes="20")
        self.assertEqual((s.estado, s.version), ("POR_ACEPTAR", 2))

    def test_una_solicitud_aceptada_ya_no_cambia(self):
        s = self.inscribir()
        self.aprobar(s)
        self.responder(s)
        self.aprobar(s, tasa_interes="90")
        self.rechazar(s)
        self.assertEqual((s.estado, s.tasa_interes), ("ACEPTADA", D("0.24")))

    def test_nadie_acepta_por_otra_persona_ni_con_un_enlace(self):
        s = self.inscribir()
        self.aprobar(s)
        self.client.force_login(self.admin)
        self.client.post(reverse("sales_finances:responder_condiciones"), {"accion": "aceptar", "version": 1})
        self.client.force_login(s.usuario)
        r = self.client.get(reverse("sales_finances:responder_condiciones"), {"accion": "aceptar", "version": 1})
        self.assertEqual(r.status_code, 405)
        s.refresh_from_db()
        self.assertEqual((s.estado, Cliente.objects.count()), ("POR_ACEPTAR", 0))

    def test_si_la_tienda_se_da_de_baja_no_puede_aceptar(self):
        s = self.inscribir()
        self.aprobar(s)
        Tienda.objects.filter(pk=self.tienda.pk).update(activo=False)
        self.responder(s)
        self.assertEqual((s.estado, Cliente.objects.count()), ("POR_ACEPTAR", 0))


class BitacoraInscripcionTests(Base):
    def test_cada_paso_queda_registrado_con_su_autor(self):
        s = self.inscribir()
        self.aprobar(s)
        self.responder(s, "no_aceptar")
        self.aprobar(s)
        self.responder(s)
        pasos = list(RegistroOperacion.objects.filter(entidad="Solicitud de crédito").order_by("id")
                     .values_list("usuario_email", "descripcion"))
        self.assertEqual([p[0] for p in pasos],
                         ["rosa@correo.pe", "admin@a.pe", "rosa@correo.pe", "admin@a.pe", "rosa@correo.pe"])
        for (_, texto), estado in zip(pasos, (
                "En revisión", "Condiciones por aceptar", "Condiciones no aceptadas",
                "Condiciones por aceptar", "Condiciones aceptadas")):
            self.assertIn(estado, texto)
        self.assertTrue(all(r.tienda == self.tienda for r in RegistroOperacion.objects.filter(
            entidad="Solicitud de crédito")))
        # La cuenta la creó la propia persona, no "Sistema".
        self.assertEqual(RegistroOperacion.objects.get(entidad="Usuario", accion="CREAR").usuario_email, "rosa@correo.pe")
        self.assertEqual(RegistroOperacion.objects.get(entidad="Cliente", accion="CREAR").usuario, s.usuario)


class PermisosSobreClientesTests(Base):
    """Solo el administrador de la tienda da de alta o baja a los clientes y fija sus condiciones."""

    def test_el_vendedor_consulta_pero_no_cambia_clientes(self):
        c = crear_cliente(self.tienda, documento="11112222")
        self.client.force_login(self.vendedor)
        r = self.client.get(reverse("sales_finances:cliente_list"))
        self.assertContains(r, "Ana Torres")
        crear, editar, baja = (
            reverse("sales_finances:cliente_create"),
            reverse("sales_finances:cliente_update", args=[c.pk]),
            reverse("sales_finances:cliente_delete", args=[c.pk]))
        for url in (crear, editar, baja):
            self.assertNotContains(r, url)
            self.assertEqual(self.client.get(url).status_code, 302)
            self.assertEqual(self.client.post(url, {**CONDICIONES, "tasa_interes": "1"}).status_code, 302)
        c.refresh_from_db()
        self.assertEqual((c.activo, c.tasa_interes, Cliente.objects.count()), (True, D("0.36"), 1))

    def test_el_alta_en_persona_sigue_funcionando_para_el_administrador(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("sales_finances:cliente_create"), {
            **CONDICIONES, "nombres": "Luis", "apellidos": "Paz", "documento": "33334444",
            "telefono": "", "email": "luis@correo.pe", "activo": "on"})
        self.assertRedirects(r, reverse("sales_finances:cliente_credenciales_generadas"))
        self.assertEqual(Cliente.objects.get().usuario.email, "luis@correo.pe")
