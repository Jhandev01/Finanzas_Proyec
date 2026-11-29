"""
Pruebas del PROCESO COMPLETO que pide el enunciado (puntos 1, 4, 5 y 6) y de los
Casos 1 y 2 del informe (sección 3.4).

A diferencia de las pruebas de fórmulas, aquí se usa el sistema como en la realidad:
se registra la venta, "pasa el tiempo", se revisa el listado y se cobra. Para mover
el reloj se reemplaza la hora actual con `en(...)`.

Ejecutar:  venv\\Scripts\\python.exe manage.py test
"""
import json
from datetime import date, datetime, time
from decimal import Decimal as D
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from catalog.models import Producto
from core.models import RegistroOperacion, Tienda
from core.tests import CLAVE, crear_tienda, crear_usuario
from sales_finances.models import (
    Cliente, CronogramaCuota, EstadoCuenta, Mora, Pago, PagoAplicacion, Venta,
)
from sales_finances.panel_cliente import condiciones_de_venta


def momento(anio, mes, dia, hora=10, minuto=0):
    """Fecha y hora de Lima."""
    return timezone.make_aware(datetime(anio, mes, dia, hora, minuto))


def en(*args):
    """Hace que el sistema crea que 'ahora' es la fecha y hora indicada."""
    return mock.patch("django.utils.timezone.now", return_value=momento(*args))


class BaseProceso(TestCase):
    dia_corte, dia_pago, hora_corte = 20, 26, time(23, 59)

    def setUp(self):
        self.tienda = crear_tienda()
        self.vendedor = crear_usuario("vendedor@bodega.pe", "VENDEDOR", self.tienda)
        self.usuario_cliente = crear_usuario("ana@correo.pe", "CLIENTE", self.tienda)
        self.cliente = Cliente.objects.create(
            tienda=self.tienda, usuario=self.usuario_cliente, nombres="Ana", apellidos="Torres",
            documento="45678912", tasa_interes=D("0.24"), tipo_tasa_interes="EFECTIVA",
            tasa_moratoria=D("0.36"), tipo_tasa_moratoria="EFECTIVA", limite_credito=D("5000"),
            max_meses_credito=6, dia_corte=self.dia_corte, dia_pago=self.dia_pago, hora_corte=self.hora_corte,
        )
        self.producto = Producto.objects.create(
            tienda=self.tienda, nombre="Canasta", precio_contado="900.00", precio_credito="1000.00")

    def _post(self, nombre, datos):
        self.client.force_login(self.vendedor)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse(nombre), data=json.dumps(datos), content_type="application/json").json()

    def vender(self, cuando, cuotas=1, cantidad=1):
        with en(*cuando):
            r = self._post("sales_finances:confirmar_venta", {
                "cliente": self.cliente.pk, "items": [{"id": self.producto.pk, "cantidad": cantidad}], "cuotas": cuotas})
        self.assertTrue(r["ok"], r)
        return Venta.objects.get(pk=r["ventaId"])

    def resumen(self, cuando):
        with en(*cuando):
            self.client.force_login(self.vendedor)
            return self.client.get(reverse("sales_finances:resumen_pago"), {"cliente": self.cliente.pk}).json()

    def pagar(self, cuando, monto):
        with en(*cuando):
            return self._post("sales_finances:confirmar_pago", {
                "cliente": self.cliente.pk, "monto": str(monto), "metodo": "EFECTIVO"})

    def ver_listado(self, cuando, **params):
        """Abre la pantalla 'Ver detalle' del cliente en la fecha indicada."""
        with en(*cuando):
            self.client.force_login(self.vendedor)
            return self.client.get(reverse("sales_finances:estado_cuenta", args=[self.cliente.pk]), params)

    @staticmethod
    def items(estado):
        return [(d.tipo_item, d.monto) for d in estado.detalles_estado_cuenta.order_by("id")]


class Caso1CuotasTests(BaseProceso):
    """Caso 1 del informe: S/ 1 000, TEA 24 %, compra 15/09, corte 20/09, pago 26/09, 3 cuotas."""

    def test_caso1_completo(self):
        venta = self.vender((2026, 9, 15), cuotas=3)
        self.assertEqual(venta.dias_gracia_primer_periodo, 11)
        self.assertEqual(venta.monto_total, D("1006.59"))
        filas = list(venta.cuotas.order_by("num_cuota").values_list(
            "fecha_vencimiento", "saldo_capital_inicial", "cuota_interes", "cuota_total",
            "cuota_capital", "saldo_capital_final"))
        # El interés de gracia se redondea a 2 decimales antes de capitalizarlo (Anexo A), por eso
        # la amortización es 329.53 y 335.49. La hoja del informe no lo redondea: 329.54 y 335.50.
        self.assertEqual(filas, [
            (date(2026, 10, 26), D("1006.59"), D("18.21"), D("347.74"), D("329.53"), D("677.06")),
            (date(2026, 11, 26), D("677.06"), D("12.25"), D("347.74"), D("335.49"), D("341.56")),
            (date(2026, 12, 26), D("341.56"), D("6.18"), D("347.74"), D("341.56"), D("0.00")),
        ])


class Caso2FinDeMesTests(BaseProceso):
    """Caso 2 del informe: compra y corte 30/09, pago pactado 26/10, pago real 05/11."""
    dia_corte = 30

    def test_caso2_completo_hasta_el_pago(self):
        venta = self.vender((2026, 9, 30))
        self.assertEqual(venta.fecha_corte_aplicable, date(2026, 9, 30))
        self.assertEqual(venta.fecha_primer_vencimiento, date(2026, 10, 26))

        r = self.resumen((2026, 11, 5))
        self.assertEqual((r["mora"], r["interes"], r["capital"], r["exigible"]), (8.71, 15.66, 1000.0, 1024.37))
        mora = Mora.objects.get()
        self.assertEqual((mora.venta_id, mora.cuota_id, mora.dias_mora), (venta.pk, None, 10))
        # La mora se calcula sobre el pago total que debió hacerse (capital + interés).
        self.assertEqual(mora.saldo_capital_vencido, D("1015.66"))

        # No se aceptan pagos parciales.
        self.assertFalse(self.pagar((2026, 11, 5), "1024.36")["ok"])
        self.assertEqual(Pago.objects.count(), 0)

        r = self.pagar((2026, 11, 5), "1024.37")
        self.assertTrue(r["ok"], r)
        self.assertEqual(
            list(PagoAplicacion.objects.order_by("orden_prelacion").values_list("tipo_aplicacion", "monto_aplicado")),
            [("MORA", D("8.71")), ("INTERES_COMPENSATORIO", D("15.66")), ("CAPITAL", D("1000.00"))])
        venta.refresh_from_db()
        self.assertEqual(venta.estado, "PAGADA")
        self.assertEqual(self.resumen((2026, 11, 20))["deudaTotal"], 0.0)

        # El listado queda como constancia: la mora está en un ítem aparte y ya no cambia.
        estado = EstadoCuenta.objects.get(fecha_corte=date(2026, 9, 30))
        self.assertEqual((estado.estado, estado.total_a_pagar), ("PAGADO", D("1024.37")))
        self.assertEqual(self.items(estado), [
            ("COMPRA", D("1000.00")), ("INTERES_COMP", D("15.66")), ("MORA", D("8.71"))])
        self.assertContains(self.ver_listado((2026, 12, 15)), "1024.37")
        estado.refresh_from_db()
        self.assertEqual(estado.total_a_pagar, D("1024.37"))

    def test_pagar_en_la_fecha_pactada_no_genera_mora(self):
        self.vender((2026, 9, 30))
        r = self.resumen((2026, 10, 26, 23))
        self.assertEqual((r["mora"], r["exigible"]), (0.0, 1015.66))
        self.assertEqual(Mora.objects.count(), 0)


class CorteYVencimientoTests(BaseProceso):
    """Punto 5: la fecha Y la hora de corte definen en qué ciclo entra la compra."""
    hora_corte = time(18, 0)

    def _fechas(self, *cuando, tipo="FIN_MES"):
        corte, _, vence = condiciones_de_venta(self.cliente, momento(*cuando), tipo)
        return corte, vence

    def test_hora_de_corte(self):
        este_mes = (date(2026, 9, 20), date(2026, 9, 26))
        mes_siguiente = (date(2026, 10, 20), date(2026, 10, 26))
        self.assertEqual(self._fechas(2026, 9, 20, 17, 59), este_mes)
        # "antes de la fecha y hora del día de corte": a la hora exacta ya pasa al siguiente.
        self.assertEqual(self._fechas(2026, 9, 20, 18, 0), mes_siguiente)
        self.assertEqual(self._fechas(2026, 9, 21), mes_siguiente)

    def test_hora_de_corte_tambien_se_usa_al_vender_cotizar_y_simular(self):
        for hora, vence in ((17, date(2026, 9, 26)), (19, date(2026, 10, 26))):
            cuando = (2026, 9, 20, hora)
            venta = self.vender(cuando)
            self.assertEqual(venta.fecha_primer_vencimiento, vence)
            with en(*cuando):
                cotizacion = self._post("sales_finances:cotizar_venta", {
                    "cliente": self.cliente.pk, "items": [{"id": self.producto.pk, "cantidad": 1}], "cuotas": 1})
                self.client.force_login(self.usuario_cliente)
                simulacion = self.client.get(
                    reverse("sales_finances:simular_compra"), {"monto": "1000", "cuotas": "1"}).json()
            self.assertEqual(simulacion["pagos"][0]["fecha"], vence.isoformat())
            # Lo cotizado, lo simulado y lo que se cobra en la fecha de pago es lo mismo.
            self.assertEqual(simulacion["pagos"][0]["monto"], cotizacion["pagos"][0]["cuota"])

    def test_la_fecha_de_pago_siempre_es_posterior_al_corte(self):
        self.cliente.dia_corte, self.cliente.dia_pago = 25, 5
        self.assertEqual(self._fechas(2026, 12, 10), (date(2026, 12, 25), date(2027, 1, 5)))
        self.cliente.dia_corte = self.cliente.dia_pago = 5
        self.assertEqual(self._fechas(2026, 9, 1), (date(2026, 9, 5), date(2026, 10, 5)))

    def test_meses_cortos(self):
        self.cliente.dia_corte, self.cliente.dia_pago = 31, 10
        self.assertEqual(self._fechas(2027, 2, 28, 10), (date(2027, 2, 28), date(2027, 3, 10)))
        self.assertEqual(self._fechas(2027, 2, 28, 18), (date(2027, 3, 31), date(2027, 4, 10)))

    def test_la_fecha_de_compra_es_la_de_lima(self):
        # 10 p. m. en Lima ya es el día siguiente en UTC: los días se cuentan con la fecha de Lima.
        self.cliente.hora_corte = time(23, 59)
        self.cliente.save()
        self.vender((2026, 9, 15, 22))
        r = self.resumen((2026, 9, 26))
        self.assertEqual(r["interes"], 6.59)   # 11 días


class MoraTests(BaseProceso):
    def test_la_mora_de_una_cuota_aumenta_cada_dia(self):
        self.vender((2026, 9, 15), cuotas=3)
        dias = []
        montos = []
        for cuando in ((2026, 10, 27), (2026, 11, 5), (2026, 11, 25)):
            montos.append(self.resumen(cuando)["mora"])
            dias.append(Mora.objects.get().dias_mora)
        self.assertEqual(dias, [1, 10, 30])
        self.assertEqual(montos, [0.30, 2.98, 9.03])
        self.assertEqual(CronogramaCuota.objects.get(num_cuota=1).estado, "MORA")

    def test_consultar_varias_veces_no_duplica_la_mora(self):
        self.vender((2026, 9, 15))
        for _ in range(3):
            self.resumen((2026, 10, 6))
        self.assertEqual(Mora.objects.count(), 1)

    def test_la_mora_se_calcula_sobre_el_pago_total_de_esa_fecha(self):
        # Compras con el mismo vencimiento: la suma de las moras es la mora del pago total.
        for dia in (1, 3, 7, 12, 15):
            self.vender((2026, 9, dia))
        r = self.resumen((2026, 10, 3))
        self.assertEqual(Mora.objects.count(), 5)
        base = sum(m.saldo_capital_vencido for m in Mora.objects.all())
        self.assertGreater(base, D("5000"))
        from sales_finances.utils_finance import calcular_interes_moratorio
        esperado = calcular_interes_moratorio(base, D("0.36"), "EFECTIVA", 7, "MENSUAL")
        self.assertEqual(D(str(r["mora"])), esperado)

    def test_usa_la_tasa_moratoria_nominal_pactada(self):
        self.cliente.tasa_moratoria, self.cliente.tipo_tasa_moratoria = D("0.36"), "NOMINAL"
        self.cliente.capitalizacion = "DIARIA"
        self.cliente.save()
        self.vender((2026, 9, 15))
        # Cambiar al cliente después no altera lo pactado en la venta.
        self.cliente.tasa_moratoria = D("0.99")
        self.cliente.save()
        r = self.resumen((2026, 10, 6))
        # 1006.59 x ((1 + 0.36/360)^10 - 1)
        self.assertEqual(r["mora"], 10.11)

    def test_las_pantallas_muestran_la_mora_al_dia_sin_generar_nada_a_mano(self):
        self.vender((2026, 9, 15))
        with en(2026, 9, 27):
            self.client.force_login(self.usuario_cliente)
            self.client.get(reverse("sales_finances:dashboard_cliente"))
        with en(2026, 10, 6):
            self.client.force_login(self.usuario_cliente)
            panel = self.client.get(reverse("sales_finances:dashboard_cliente"))
            self.client.force_login(self.vendedor)
            cobranza = self.client.get(reverse("estado_cuenta_list"))
        self.assertEqual(panel.context["mora"], D("8.63"))
        self.assertEqual(cobranza.context["mora_total"], D("8.63"))

    def test_la_mora_la_registra_el_sistema_y_no_quien_abre_la_pantalla(self):
        self.vender((2026, 9, 15))
        with self.captureOnCommitCallbacks(execute=True):
            self.resumen((2026, 10, 6))
        registro = RegistroOperacion.objects.get(entidad="Mora")
        self.assertEqual((registro.usuario, registro.usuario_email), (None, "Sistema"))
        self.assertEqual(registro.tienda, self.tienda)


class ListadoDeCorteTests(BaseProceso):
    """Punto 6: en la fecha de corte se genera el listado de lo que se paga en la fecha pactada."""

    def test_no_se_genera_antes_de_la_hora_de_corte(self):
        self.vender((2026, 9, 15))
        r = self.ver_listado((2026, 9, 20, 23, 58))
        self.assertEqual(EstadoCuenta.objects.count(), 0)
        self.assertContains(r, "20/09/2026")
        self.ver_listado((2026, 9, 20, 23, 59))
        self.assertEqual(EstadoCuenta.objects.get().fecha_corte, date(2026, 9, 20))

    def test_compras_ordenadas_por_fecha_con_interes_hasta_la_fecha_de_pago(self):
        segunda = self.vender((2026, 9, 15))
        primera = self.vender((2026, 9, 14))
        otra = self.vender((2026, 9, 21))        # después del corte: no entra
        # Aunque se abra después (23/09), conserva la fecha de corte y el interés hasta el 26/09.
        pagina = self.ver_listado((2026, 9, 23))
        estado = EstadoCuenta.objects.get()
        self.assertEqual((estado.fecha_corte, estado.fecha_pago_pactada), (date(2026, 9, 20), date(2026, 9, 26)))
        detalle = list(estado.detalles_estado_cuenta.order_by("id").values_list("tipo_item", "venta_id", "monto"))
        self.assertEqual(detalle, [
            ("COMPRA", primera.pk, D("1000.00")), ("INTERES_COMP", primera.pk, D("7.20")),
            ("COMPRA", segunda.pk, D("1000.00")), ("INTERES_COMP", segunda.pk, D("6.59")),
        ])
        self.assertNotIn(otra.pk, [v for _, v, _ in detalle])
        self.assertEqual(estado.total_a_pagar, D("2013.79"))
        self.assertEqual(
            estado.total_a_pagar,
            estado.saldo_anterior + estado.cargos_nuevos + estado.interes_compensatorio + estado.interes_moratorio)
        self.assertEqual(estado.total_a_pagar, sum(m for _, _, m in detalle))
        self.assertContains(pagina, "14/09/2026")
        self.assertContains(pagina, "12 días")
        # El total del listado es exactamente lo que se cobra en la fecha de pago.
        self.assertEqual(D(str(self.resumen((2026, 9, 26))["exigible"])), estado.total_a_pagar)

    def test_solo_incluye_la_cuota_que_vence_en_esa_fecha_de_pago(self):
        self.vender((2026, 9, 15), cuotas=3)
        self.ver_listado((2026, 9, 22))
        self.assertEqual(EstadoCuenta.objects.count(), 0)   # en setiembre no hay cuota por pagar
        self.ver_listado((2026, 10, 22))
        estado = EstadoCuenta.objects.get()
        self.assertEqual((estado.fecha_corte, estado.fecha_pago_pactada), (date(2026, 10, 20), date(2026, 10, 26)))
        self.assertEqual(estado.total_a_pagar, D("347.74"))
        self.assertEqual(sum(m for _, m in self.items(estado)), D("347.74"))

    def test_mora_en_un_item_aparte_con_dias_y_tasa(self):
        self.vender((2026, 9, 14))
        self.vender((2026, 9, 15))
        pagina = self.ver_listado((2026, 10, 6))
        estado = EstadoCuenta.objects.get()
        moras = estado.detalles_estado_cuenta.filter(tipo_item="MORA")
        self.assertEqual(moras.count(), 1)      # un ítem por el pago total de esa fecha
        self.assertEqual(moras.get().monto, estado.interes_moratorio)
        self.assertEqual(estado.estado, "VENCIDO")
        self.assertContains(pagina, "Intereses por mora")
        self.assertContains(pagina, "10 días")
        self.assertContains(pagina, "36 %")

    def test_lo_atrasado_pasa_al_siguiente_listado_y_el_anterior_queda_como_constancia(self):
        self.vender((2026, 9, 15))
        self.vender((2026, 9, 25))
        self.ver_listado((2026, 10, 22))
        sep, octu = EstadoCuenta.objects.order_by("fecha_corte")
        self.assertEqual((sep.fecha_corte, octu.fecha_corte), (date(2026, 9, 20), date(2026, 10, 20)))
        self.assertEqual(octu.saldo_anterior, D("1006.59"))
        self.assertEqual(octu.interes_moratorio, sep.interes_moratorio)

        # Paga solo lo atrasado: setiembre queda pagado con su mora y octubre solo con lo suyo.
        r = self.resumen((2026, 10, 22))
        self.assertTrue(self.pagar((2026, 10, 22), r["exigible"])["ok"])
        sep.refresh_from_db()
        octu.refresh_from_db()
        self.assertEqual((sep.estado, D(str(r["exigible"]))), ("PAGADO", sep.total_a_pagar))
        self.assertIn("MORA", [t for t, _ in self.items(sep)])
        self.assertEqual((octu.estado, octu.saldo_anterior, octu.interes_moratorio), ("GENERADO", D("0"), D("0")))
        # El listado pagado se puede volver a consultar.
        self.assertContains(self.ver_listado((2026, 10, 23), listado=sep.pk), "Intereses por mora")

    def test_no_se_puede_ver_el_listado_de_otro_cliente(self):
        self.vender((2026, 9, 15))
        self.ver_listado((2026, 9, 22))
        ajeno = EstadoCuenta.objects.get()
        otro = Cliente.objects.create(
            tienda=self.tienda, nombres="Luis", apellidos="Paz", documento="11112222", tasa_interes=D("0.1"),
            tasa_moratoria=D("0.1"), limite_credito=D("10"), dia_corte=20, dia_pago=26)
        with en(2026, 9, 22):
            r = self.client.get(reverse("sales_finances:estado_cuenta", args=[otro.pk]), {"listado": ajeno.pk})
        self.assertEqual(r.status_code, 404)

    def test_volver_a_abrir_sin_cambios_no_reescribe_nada(self):
        self.vender((2026, 9, 15))
        self.ver_listado((2026, 10, 6))
        estado = EstadoCuenta.objects.get()
        ids = list(estado.detalles_estado_cuenta.values_list("id", flat=True))
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from sales_finances.services import generar_corte
        with CaptureQueriesContext(connection) as consultas, en(2026, 10, 6):
            resultado = generar_corte(tienda=self.tienda)
        escrituras = [c["sql"] for c in consultas if c["sql"].startswith(("INSERT", "UPDATE", "DELETE"))]
        self.assertEqual(escrituras, [])
        self.assertEqual(resultado["estados_cuenta_generados"] + resultado["moras_actualizadas"], 0)
        self.assertEqual(list(estado.detalles_estado_cuenta.values_list("id", flat=True)), ids)

    def test_el_comando_no_acepta_fechas_futuras(self):
        self.vender((2026, 9, 15))
        with en(2026, 9, 21):
            call_command("generar_corte", "--fecha", "2026-12-31", stdout=StringIO())
        self.assertEqual((Mora.objects.count(), EstadoCuenta.objects.count()), (0, 0))

    def test_comando_para_generar_los_listados_automaticamente(self):
        self.vender((2026, 9, 15))
        with en(2026, 9, 21):
            call_command("generar_corte", stdout=StringIO())
        self.assertEqual(EstadoCuenta.objects.get().fecha_corte, date(2026, 9, 20))


class BajaDeTiendaTests(BaseProceso):
    """Punto 1: al dar de baja una tienda, sus usuarios dejan de tener acceso."""

    def _entra(self, email):
        self.client.logout()
        return self.client.post(reverse("login"), {"email": email, "password": CLAVE})

    def test_baja_bloquea_el_login_de_todos_sus_usuarios_y_el_alta_lo_devuelve(self):
        Tienda.objects.filter(pk=self.tienda.pk).update(activo=False)
        for email in ("vendedor@bodega.pe", "ana@correo.pe"):
            r = self._entra(email)
            self.assertNotIn("_auth_user_id", self.client.session)
            self.assertContains(r, "dada de baja")
        # Sin la contraseña correcta no se revela el estado de la tienda.
        r = self.client.post(reverse("login"), {"email": "vendedor@bodega.pe", "password": "mala"})
        self.assertNotContains(r, "dada de baja")

        Tienda.objects.filter(pk=self.tienda.pk).update(activo=True)
        self.assertEqual(self._entra("vendedor@bodega.pe").status_code, 302)

    def test_baja_corta_las_sesiones_ya_abiertas(self):
        self.client.force_login(self.vendedor)
        url = reverse("sales_finances:cliente_list")
        self.assertEqual(self.client.get(url).status_code, 200)
        Tienda.objects.filter(pk=self.tienda.pk).update(activo=False)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r["Location"].startswith(reverse("login")))
        r = self.client.post(reverse("sales_finances:confirmar_venta"), data="{}", content_type="application/json")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Venta.objects.count(), 0)

    def test_la_baja_no_afecta_al_administrador_general_ni_a_otras_tiendas(self):
        otra = crear_tienda("Bodega B", "20131312955")
        crear_usuario("b@b.pe", "ADMINISTRADOR", otra)
        crear_usuario("sistema@credilocal.pe", "ADMIN_SISTEMA")
        crear_usuario("super@credilocal.pe", "ADMINISTRADOR", self.tienda, is_superuser=True)
        Tienda.objects.filter(pk=self.tienda.pk).update(activo=False)
        for email in ("b@b.pe", "sistema@credilocal.pe", "super@credilocal.pe"):
            self.assertEqual(self._entra(email).status_code, 302, email)
