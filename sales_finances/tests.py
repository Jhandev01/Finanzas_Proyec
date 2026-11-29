"""
Pruebas del motor financiero y del flujo venta -> pago (con su registro en la bitácora).

Ejecutar:  venv\\Scripts\\python.exe manage.py test
"""
import json
from datetime import date, time
from decimal import Decimal
from io import StringIO
from types import SimpleNamespace

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from catalog.models import Producto
from core.models import RegistroOperacion
from core.tests import crear_cliente, crear_tienda, crear_usuario
from sales_finances.models import Cliente, CronogramaCuota, Pago, PagoAplicacion, SolicitudCredito, Venta
from sales_finances.panel_cliente import condiciones_de_venta
from sales_finances.utils_finance import calcular_interes_moratorio, imputar_pago


class FormulasTests(TestCase):
    """Valores esperados de la sección 3.4 (Diseño de datos de prueba) y del material del curso."""

    def test_ejemplos_del_curso_sin_diferencias(self):
        salida = StringIO()
        call_command("probar_formulas", stdout=salida)
        self.assertIn("0 con diferencias", salida.getvalue())

    def test_caso1_dias_de_gracia_del_enunciado(self):
        # Compra 15/09, corte 20/09, pago 26/09 -> 11 días de gracia; primera cuota 26/10.
        cliente = SimpleNamespace(dia_corte=20, dia_pago=26, hora_corte=time(23, 59))
        corte, gracia, primera = condiciones_de_venta(cliente, date(2026, 9, 15), "CUOTAS")
        self.assertEqual(corte, date(2026, 9, 20))
        self.assertEqual(gracia, 11)
        self.assertEqual(primera, date(2026, 10, 26))

    def test_caso2_interes_moratorio(self):
        # Base exigible S/ 1 015,66, TEA moratoria 36 %, 10 días de atraso -> S/ 8,71.
        self.assertEqual(calcular_interes_moratorio(Decimal("1015.66"), Decimal("0.36"), "EFECTIVA", 10),
                         Decimal("8.71"))

    def test_prelacion_mora_interes_capital(self):
        # Pago de 100 con mora 30, interés 50 y capital 500: 30 a mora, 50 a interés, 20 a capital.
        resultado = imputar_pago(Decimal("100"), Decimal("30"), Decimal("50"), Decimal("500"))
        valores = list(resultado.values()) if isinstance(resultado, dict) else list(resultado)
        self.assertEqual([Decimal(str(v)) for v in valores[:3]], [Decimal("30"), Decimal("50"), Decimal("20")])


class CapitalizacionPorDefectoTests(TestCase):
    def test_si_no_se_indica_la_capitalizacion_es_diaria(self):
        """Norma del curso: U1-07, diapositivas 9 y 23."""
        self.assertEqual(Cliente().capitalizacion, "DIARIA")
        self.assertEqual(SolicitudCredito().capitalizacion, "DIARIA")


class VentaYPagoTests(TestCase):
    def setUp(self):
        self.tienda = crear_tienda()
        self.vendedor = crear_usuario("vendedor@bodega.pe", "VENDEDOR", self.tienda)
        self.cliente = crear_cliente(self.tienda)
        self.producto = Producto.objects.create(
            tienda=self.tienda, nombre="Arroz 5 kg", precio_contado="25.00", precio_credito="30.00",
        )
        self.client.force_login(self.vendedor)

    def _vender(self, cantidad, cuotas):
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(
                reverse("sales_finances:confirmar_venta"),
                data=json.dumps({"cliente": self.cliente.pk, "items": [{"id": self.producto.pk, "cantidad": cantidad}],
                                 "cuotas": cuotas}),
                content_type="application/json",
            )
        return r.json()

    def test_venta_en_cuotas_genera_cronograma_y_usa_precio_de_la_bd(self):
        respuesta = self._vender(cantidad=2, cuotas=3)
        self.assertTrue(respuesta["ok"], respuesta)
        venta = Venta.objects.get(pk=respuesta["ventaId"])
        self.assertEqual(venta.tipo_pago, "CUOTAS")
        self.assertEqual(venta.usuario_registro, self.vendedor)
        self.assertEqual(venta.detalles.get().precio_unitario, Decimal("30.00"))
        self.assertEqual(CronogramaCuota.objects.filter(venta=venta).count(), 3)
        _, gracia, primera = condiciones_de_venta(self.cliente, timezone.localdate(), "CUOTAS")
        self.assertEqual(venta.dias_gracia_primer_periodo, gracia)
        self.assertEqual(venta.fecha_primer_vencimiento, primera)

    def test_no_permite_superar_la_linea_de_credito(self):
        respuesta = self._vender(cantidad=40, cuotas=1)  # 40 x 30 = 1 200 > límite 1 000
        self.assertFalse(respuesta["ok"])
        self.assertEqual(Venta.objects.count(), 0)

    def test_pago_se_aplica_por_prelacion_y_queda_en_la_bitacora(self):
        self._vender(cantidad=2, cuotas=1)
        resumen = self.client.get(reverse("sales_finances:resumen_pago"), {"cliente": self.cliente.pk}).json()
        exigible = Decimal(str(resumen["exigible"])).quantize(Decimal("0.01"))
        self.assertGreater(exigible, 0)

        # Un pago menor a lo exigible se rechaza (no se aceptan pagos parciales).
        r = self.client.post(
            reverse("sales_finances:confirmar_pago"),
            data=json.dumps({"cliente": self.cliente.pk, "monto": "1.00", "metodo": "EFECTIVO"}),
            content_type="application/json",
        )
        self.assertFalse(r.json()["ok"])

        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(
                reverse("sales_finances:confirmar_pago"),
                data=json.dumps({"cliente": self.cliente.pk, "monto": str(exigible), "metodo": "YAPE",
                                 "referencia": "123456"}),
                content_type="application/json",
            )
        self.assertTrue(r.json()["ok"], r.json())
        pago = Pago.objects.get()
        aplicaciones = PagoAplicacion.objects.filter(pago=pago).order_by("orden_prelacion")
        self.assertEqual(sum(a.monto_aplicado for a in aplicaciones), exigible)
        orden = {"MORA": 1, "INTERES_COMPENSATORIO": 2, "CAPITAL": 3}
        tipos = [orden[a.tipo_aplicacion] for a in aplicaciones]
        self.assertEqual(tipos, sorted(tipos))

        venta_log = RegistroOperacion.objects.get(accion="CREAR", entidad="Venta")
        self.assertEqual(venta_log.usuario, self.vendedor)
        self.assertIn("60.00", venta_log.descripcion)
        pago_log = RegistroOperacion.objects.get(accion="CREAR", entidad="Pago")
        self.assertIn(str(exigible), pago_log.descripcion)
        self.assertEqual(pago_log.tienda, self.tienda)
