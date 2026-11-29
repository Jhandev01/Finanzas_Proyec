"""
Pruebas de acceso, permisos por rol y bitácora de operaciones.

Ejecutar:  venv\\Scripts\\python.exe manage.py test
"""
from django.test import TestCase
from django.urls import reverse
from django.utils.translation import get_language

from core.models import RegistroOperacion, Tienda, Usuario
from sales_finances.models import Cliente

CLAVE = "ClaveSegura#2026"


def crear_tienda(nombre="Bodega Central", ruc="20100070970"):
    return Tienda.objects.create(nombre=nombre, ruc=ruc)


def crear_usuario(email, rol, tienda=None, **extra):
    return Usuario.objects.create_user(email=email, password=CLAVE, rol=rol, tienda=tienda, **extra)


def crear_cliente(tienda, documento="45678912", usuario=None):
    return Cliente.objects.create(
        tienda=tienda, usuario=usuario, nombres="Ana", apellidos="Torres", documento=documento,
        tasa_interes="0.36", tasa_moratoria="0.36", limite_credito="1000", max_meses_credito=6,
        dia_corte=20, dia_pago=26,
    )


class LoginTests(TestCase):
    """El enunciado exige ingresar con usuario (correo) y contraseña."""

    def setUp(self):
        self.tienda = crear_tienda()
        self.admin_tienda = crear_usuario("admin@bodega.pe", "ADMINISTRADOR", self.tienda)

    def test_pagina_de_login_disponible(self):
        r = self.client.get(reverse("login"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Iniciar sesión")

    def test_login_correcto_inicia_sesion(self):
        r = self.client.post(reverse("login"), {"email": "admin@bodega.pe", "password": CLAVE})
        self.assertRedirects(r, reverse("home"), fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.admin_tienda.pk)

    def test_login_no_distingue_mayusculas_en_el_correo(self):
        r = self.client.post(reverse("login"), {"email": "ADMIN@Bodega.pe", "password": CLAVE})
        self.assertEqual(r.status_code, 302)

    def test_contrasena_incorrecta_no_inicia_sesion(self):
        r = self.client.post(reverse("login"), {"email": "admin@bodega.pe", "password": "otra"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Correo o contraseña incorrectos")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_contrasena_se_guarda_cifrada(self):
        self.assertNotEqual(self.admin_tienda.password, CLAVE)
        self.assertTrue(self.admin_tienda.password.startswith("pbkdf2_sha256$"))

    def test_sin_sesion_redirige_al_login(self):
        for nombre in ("sales_finances:cliente_list", "catalog:producto_list",
                       "sales_finances:registrar_venta", "core:bitacora"):
            r = self.client.get(reverse(nombre))
            self.assertEqual(r.status_code, 302, nombre)
            self.assertTrue(r["Location"].startswith(reverse("login")), nombre)

    def test_cerrar_sesion(self):
        self.client.login(username="admin@bodega.pe", password=CLAVE)
        self.client.get(reverse("logout"))
        self.assertNotIn("_auth_user_id", self.client.session)


class PermisosPorRolTests(TestCase):
    def setUp(self):
        self.tienda_a = crear_tienda("Bodega A", "20100070970")
        self.tienda_b = crear_tienda("Bodega B", "20131312955")
        self.admin_sistema = crear_usuario("sistema@credilocal.pe", "ADMIN_SISTEMA")
        self.admin_a = crear_usuario("admin@a.pe", "ADMINISTRADOR", self.tienda_a)
        self.vendedor_a = crear_usuario("vendedor@a.pe", "VENDEDOR", self.tienda_a)
        self.usuario_cliente = crear_usuario("ana@correo.pe", "CLIENTE", self.tienda_a)
        self.cliente_a = crear_cliente(self.tienda_a, usuario=self.usuario_cliente)
        self.cliente_b = crear_cliente(self.tienda_b, documento="87654321")

    def test_solo_admin_sistema_gestiona_tiendas(self):
        self.client.force_login(self.admin_sistema)
        self.assertEqual(self.client.get(reverse("core:tienda_list")).status_code, 200)
        for usuario in (self.admin_a, self.vendedor_a, self.usuario_cliente):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(reverse("core:tienda_list")).status_code, 302, usuario.email)

    def test_cliente_no_entra_a_pantallas_de_la_tienda(self):
        self.client.force_login(self.usuario_cliente)
        r = self.client.get(reverse("sales_finances:cliente_list"))
        self.assertRedirects(r, reverse("sales_finances:dashboard_cliente"), fetch_redirect_response=False)

    def test_tienda_no_ve_clientes_de_otra_tienda(self):
        self.client.force_login(self.admin_a)
        r = self.client.get(reverse("sales_finances:estado_cuenta", args=[self.cliente_b.pk]))
        self.assertEqual(r.status_code, 404)

    def test_cliente_ve_solo_su_cuenta(self):
        self.client.force_login(self.usuario_cliente)
        r = self.client.get(reverse("sales_finances:dashboard_cliente"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Ana")
        r = self.client.get(reverse("sales_finances:estado_cuenta", args=[self.cliente_b.pk]))
        self.assertNotEqual(r.status_code, 200)

    def test_bitacora_solo_para_el_administrador_general(self):
        for usuario, esperado in ((self.admin_sistema, 200), (self.admin_a, 302),
                                  (self.vendedor_a, 302), (self.usuario_cliente, 302)):
            self.client.force_login(usuario)
            self.assertEqual(self.client.get(reverse("core:bitacora")).status_code, esperado, usuario.email)
            # El enlace del menú aparece solo a quien puede entrar.
            menu = self.client.get(reverse("ayuda"))
            verificar = self.assertContains if esperado == 200 else self.assertNotContains
            verificar(menu, reverse("core:bitacora"))

    def test_admin_de_tienda_no_ve_la_bitacora_por_el_panel_de_django(self):
        # En la app, los administradores de tienda se crean con is_staff=True.
        admin_staff = crear_usuario("staff@a.pe", "ADMINISTRADOR", self.tienda_a, is_staff=True)
        self.client.force_login(admin_staff)
        r = self.client.get(reverse("admin:core_registrooperacion_changelist"))
        self.assertEqual(r.status_code, 403)


class BitacoraTests(TestCase):
    """El enunciado exige registrar todas las operaciones en la base de datos."""

    def setUp(self):
        self.admin_sistema = crear_usuario("sistema@credilocal.pe", "ADMIN_SISTEMA", is_superuser=True, is_staff=True)

    def test_registra_login_correcto_fallido_y_logout(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("login"), {"email": "sistema@credilocal.pe", "password": "mala"})
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("login"), {"email": "sistema@credilocal.pe", "password": CLAVE})
        with self.captureOnCommitCallbacks(execute=True):
            self.client.get(reverse("logout"))

        acciones = list(RegistroOperacion.objects.order_by("id").values_list("accion", flat=True))
        self.assertIn("LOGIN_FALLIDO", acciones)
        self.assertIn("LOGIN", acciones)
        self.assertEqual(acciones[-1], "LOGOUT")
        fallido = RegistroOperacion.objects.get(accion="LOGIN_FALLIDO")
        self.assertEqual(fallido.usuario_email, "sistema@credilocal.pe")
        self.assertEqual(fallido.ip, "127.0.0.1")

    def test_registra_alta_y_baja_de_tienda_con_su_usuario(self):
        self.client.force_login(self.admin_sistema)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("core:tienda_create"), {
                "nombre": "Bodega Nueva", "ruc": "20100070970", "direccion": "Av. Lima 123",
                "telefono": "014567890", "email": "bodega@nueva.pe", "email_admin": "admin@nueva.pe",
                "nombre_admin": "Luis", "apellido_admin": "Paredes", "activo": "on",
            })
        tienda = Tienda.objects.get(ruc="20100070970")
        alta = RegistroOperacion.objects.get(accion="CREAR", entidad="Tienda")
        self.assertEqual(alta.usuario, self.admin_sistema)
        self.assertEqual(alta.tienda, tienda)
        self.assertTrue(RegistroOperacion.objects.filter(accion="CREAR", entidad="Usuario").exists())

        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("core:tienda_delete", args=[tienda.pk]))
        self.assertTrue(RegistroOperacion.objects.filter(accion="BAJA", entidad="Tienda", objeto_id=str(tienda.pk)).exists())

    def test_administrador_general_ve_las_operaciones_de_todas_las_tiendas(self):
        tienda_a = crear_tienda("Bodega A", "20100070970")
        tienda_b = crear_tienda("Bodega B", "20131312955")
        RegistroOperacion.objects.create(accion="CREAR", descripcion="operación de A", tienda=tienda_a)
        RegistroOperacion.objects.create(accion="CREAR", descripcion="operación de B", tienda=tienda_b)

        self.client.force_login(self.admin_sistema)
        r = self.client.get(reverse("core:bitacora"))
        self.assertContains(r, "operación de A")
        self.assertContains(r, "operación de B")

    def test_se_puede_ver_una_sola_tienda(self):
        tienda_a = crear_tienda("Bodega A", "20100070970")
        tienda_b = crear_tienda("Bodega B", "20131312955")
        tienda_b.activo = False
        tienda_b.save()
        RegistroOperacion.objects.create(accion="CREAR", descripcion="operación de A", tienda=tienda_a)
        RegistroOperacion.objects.create(accion="EDITAR", descripcion="cambio de A", tienda=tienda_a)
        RegistroOperacion.objects.create(accion="CREAR", descripcion="operación de B", tienda=tienda_b)
        RegistroOperacion.objects.create(accion="LOGIN", descripcion="operación sin tienda")
        self.client.force_login(self.admin_sistema)

        def descripciones(**filtros):
            r = self.client.get(reverse("core:bitacora"), filtros)
            self.assertEqual(r.status_code, 200)
            return {x.descripcion for x in r.context["registros"]}, r

        de_a, r = descripciones(tienda=tienda_a.pk)
        self.assertEqual(de_a, {"operación de A", "cambio de A"})
        self.assertContains(r, f'<option value="{tienda_a.pk}" selected>')
        # Se combina con los demás filtros
        self.assertEqual(descripciones(tienda=tienda_a.pk, accion="EDITAR")[0], {"cambio de A"})
        # Las operaciones de una tienda inactiva también se pueden consultar
        de_b, r = descripciones(tienda=tienda_b.pk)
        self.assertEqual(de_b, {"operación de B"})
        self.assertContains(r, "(inactiva)")
        # Un valor que no es una tienda no causa un error
        for valor in ("", "abc", "²", "9" * 30):
            self.assertIn("operación sin tienda", descripciones(tienda=valor)[0])

    def test_el_filtro_de_tienda_se_conserva_al_cambiar_de_pagina(self):
        tienda = crear_tienda("Bodega A", "20100070970")
        otra = crear_tienda("Bodega B", "20131312955")
        for n in range(30):
            RegistroOperacion.objects.create(accion="CREAR", descripcion=f"A{n}", tienda=tienda)
            RegistroOperacion.objects.create(accion="CREAR", descripcion=f"B{n}", tienda=otra)
        self.client.force_login(self.admin_sistema)
        r = self.client.get(reverse("core:bitacora"), {"tienda": tienda.pk})
        self.assertContains(r, f"?tienda={tienda.pk}&page=2")
        r = self.client.get(reverse("core:bitacora"), {"tienda": tienda.pk, "page": 2})
        self.assertEqual([x.tienda for x in r.context["registros"]], [tienda] * 5)

    def test_el_acceso_fallido_se_asocia_a_la_tienda_de_la_cuenta(self):
        tienda = crear_tienda("Bodega A", "20100070970")
        crear_usuario("admin@a.pe", "ADMIN_TIENDA", tienda=tienda)
        for correo in ("ADMIN@a.pe", "desconocido@a.pe"):
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse("login"), {"email": correo, "password": "mala"})
        fallidos = RegistroOperacion.objects.filter(accion="LOGIN_FALLIDO")
        de_la_cuenta = fallidos.filter(usuario_email__iexact="admin@a.pe")
        self.assertTrue(de_la_cuenta.exists())
        for registro in de_la_cuenta:   # también si el correo se escribe en mayúsculas
            self.assertEqual((registro.tienda, registro.usuario), (tienda, None))
        self.assertIsNone(fallidos.get(usuario_email="desconocido@a.pe").tienda)

    def test_bitacora_es_de_solo_lectura_en_el_admin(self):
        self.client.force_login(self.admin_sistema)
        registro = RegistroOperacion.objects.create(accion="LOGIN", descripcion="x")
        r = self.client.post(reverse("admin:core_registrooperacion_delete", args=[registro.pk]), {"post": "yes"})
        self.assertEqual(r.status_code, 403)
        self.assertTrue(RegistroOperacion.objects.filter(pk=registro.pk).exists())


class PanelDeDjangoTests(TestCase):
    """La bitácora de /admin/ debe verse bien con DEBUG = False."""

    def test_entrega_los_estilos_y_no_otros_archivos(self):
        for archivo in ("admin/css/base.css", "admin/js/theme.js", "core/admin.css"):
            self.assertEqual(self.client.get(f"/static/{archivo}").status_code, 200, archivo)
        for archivo in ("", "admin/", "db.sqlite3", "../db.sqlite3", "..%2Fdb.sqlite3", "../backend/settings.py",
                        "core/../../../backend/settings.py", "..%5Cdb.sqlite3", "C:/Windows/win.ini"):
            self.assertIn(self.client.get(f"/static/{archivo}").status_code, (400, 404), archivo)

    def test_bitacora_en_espanol_y_por_tienda_sin_cambiar_el_resto(self):
        tienda = crear_tienda("Bodega A", "20100070970")
        otra = crear_tienda("Bodega B", "20131312955")
        RegistroOperacion.objects.create(accion="CREAR", descripcion="operación de A", tienda=tienda)
        RegistroOperacion.objects.create(accion="CREAR", descripcion="operación de B", tienda=otra)
        self.client.force_login(crear_usuario("sistema@credilocal.pe", "ADMIN_SISTEMA", is_superuser=True, is_staff=True))

        r = self.client.get(reverse("admin:core_registrooperacion_changelist"), {"tienda__id__exact": tienda.pk})
        self.assertContains(r, "<h1>Bitácora de operaciones</h1>", html=True)
        self.assertContains(r, "CrediLocal · Administración")
        self.assertContains(r, "Filtrar por Fecha y hora")
        self.assertContains(r, '<span class="accion accion-crear">Registro</span>', html=True)
        self.assertContains(r, "operación de A")
        self.assertNotContains(r, "operación de B")
        for ingles in ("Select ", "Filter by", "Log out", ">Search<"):
            self.assertNotContains(r, ingles)
        # El idioma solo cambia dentro de /admin/
        self.assertEqual(get_language(), "en-us")
        self.assertContains(self.client.get(reverse("admin:index")), "Cerrar sesión")


class AyudaTests(TestCase):
    def test_ayuda_es_publica_y_tiene_las_secciones(self):
        r = self.client.get(reverse("ayuda"))
        self.assertEqual(r.status_code, 200)
        for texto in ("Acceso al sistema", "Preguntas frecuentes", "Soporte técnico"):
            self.assertContains(r, texto)

    def test_login_enlaza_a_la_ayuda(self):
        self.assertContains(self.client.get(reverse("login")), reverse("ayuda"))
