"""
Punto 6.b del enunciado: ayuda sobre la forma de uso "en cada uno de los campos".

Abre cada pantalla con campos y comprueba que cada uno esté vinculado (aria-describedby)
con un texto de ayuda de la misma página.

Ejecutar:  venv\\Scripts\\python.exe manage.py test
"""
from html.parser import HTMLParser

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.tests import CLAVE, crear_cliente, crear_tienda, crear_usuario
from sales_finances.models import SolicitudCredito

SIN_CIERRE = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}


class Pagina(HTMLParser):
    """Junta los campos visibles y el texto de cada elemento con id."""

    def __init__(self, html):
        super().__init__()
        self.campos, self.textos, self.abiertos = [], {}, []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        es_campo = tag in ("input", "select", "textarea") and attrs.get("type") not in ("hidden", "submit", "button")
        if es_campo or attrs.get("role") == "radiogroup":
            self.campos.append(attrs)
        if attrs.get("id"):
            self.textos.setdefault(attrs["id"], "")
        if tag not in SIN_CIERRE:
            self.abiertos.append((tag, attrs.get("id")))

    def handle_endtag(self, tag):
        while self.abiertos:
            if self.abiertos.pop()[0] == tag:
                break

    def handle_data(self, data):
        for _, id_ in self.abiertos:
            if id_:
                self.textos[id_] += data.strip()

    def sin_ayuda(self):
        faltan = []
        for campo in self.campos:
            ids = (campo.get("aria-describedby") or "").split()
            if not any(len(self.textos.get(i, "")) >= 15 for i in ids):
                faltan.append(campo.get("id") or campo.get("name") or str(campo))
        return faltan


class AyudaEnCadaCampoTests(TestCase):
    def setUp(self):
        tienda = crear_tienda()
        self.admin = crear_usuario("admin@a.pe", "ADMINISTRADOR", tienda)
        self.sistema = crear_usuario("sistema@credilocal.pe", "ADMIN_SISTEMA")
        self.usuario_cliente = crear_usuario("ana@correo.pe", "CLIENTE", tienda)
        self.cliente = crear_cliente(tienda, usuario=self.usuario_cliente)
        self.tienda = tienda

        def solicitud(correo, estado):
            usuario = crear_usuario(correo, "CLIENTE", tienda)
            return SolicitudCredito.objects.create(
                tienda=tienda, usuario=usuario, nombres="Rosa", apellidos="Quispe", documento="11112222",
                telefono="987654321", fecha_consentimiento=timezone.now(), estado=estado, motivo_rechazo="Motivo")
        self.pendiente = solicitud("p@correo.pe", "PENDIENTE")
        self.rechazada = solicitud("r@correo.pe", "RECHAZADA")

    def revisar(self, usuario, nombre, *args, minimo=1, datos=None):
        if usuario:
            self.client.force_login(usuario)
        else:
            self.client.logout()
        url = reverse(nombre, args=args)
        r = self.client.get(url) if datos is None else self.client.post(url, datos)
        self.assertEqual(r.status_code, 200, nombre)
        pagina = Pagina(r.content.decode())
        self.assertGreaterEqual(len(pagina.campos), minimo, f"{nombre}: no se encontraron los campos esperados")
        self.assertEqual(pagina.sin_ayuda(), [], f"{nombre}: campos sin ayuda")

    def test_pantallas_publicas(self):
        self.revisar(None, "login", minimo=3)
        self.revisar(None, "registro", minimo=9)

    def test_pantallas_del_administrador_general(self):
        self.revisar(self.sistema, "core:tienda_create", minimo=7)
        self.revisar(self.sistema, "core:tienda_update", self.tienda.pk, minimo=6)
        self.revisar(self.sistema, "core:bitacora", minimo=5)

    def test_pantallas_de_la_tienda(self):
        for nombre, args, minimo in (
                ("catalog:producto_list", (), 11),
                ("sales_finances:cliente_list", (), 1),
                ("sales_finances:cliente_create", (), 17),
                ("sales_finances:cliente_update", (self.cliente.pk,), 16),
                ("sales_finances:solicitud_detalle", (self.pendiente.pk,), 12),
                ("sales_finances:registrar_venta", (), 3),
                ("sales_finances:registrar_pago", (), 4),
                ("cambiar_clave", (), 3)):
            with self.subTest(pantalla=nombre):
                self.revisar(self.admin, nombre, *args, minimo=minimo)

    def test_pantallas_del_cliente(self):
        self.revisar(self.usuario_cliente, "sales_finances:dashboard_cliente", minimo=2)
        self.revisar(self.rechazada.usuario, "sales_finances:mi_solicitud", minimo=4)

    def test_la_ayuda_sigue_visible_cuando_hay_errores(self):
        self.revisar(None, "registro", minimo=9, datos={"password1": CLAVE})
        self.revisar(self.admin, "sales_finances:cliente_create", minimo=17, datos={"nombres": "1"})
        self.revisar(self.admin, "catalog:producto_create", minimo=11, datos={"nombre": "x"})
        self.revisar(self.sistema, "core:tienda_create", minimo=7, datos={"ruc": "1"})
