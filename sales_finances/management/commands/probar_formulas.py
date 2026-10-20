"""
Comprueba las fórmulas del sistema contra los ejemplos resueltos en los PPT del curso.

Uso:   python manage.py probar_formulas

No toca la base de datos: solo calcula y compara. Para cada ejemplo muestra:
  - de qué PPT sale,
  - el resultado que da el profesor,
  - el resultado que calcula el sistema,
  - OK si coinciden.
"""
from decimal import Decimal

from django.core.management.base import BaseCommand

from sales_finances.utils_finance import (
    calcular_cronograma_frances,
    calcular_cuota_francesa,
    calcular_interes_compensatorio,
    imputar_pago,
    redondear_monto,
    tasa_efectiva_del_periodo,
)


def porcentaje(tasa):
    """0.0824321 -> 8.243216 (para comparar con lo que dice el PPT)."""
    return float(tasa * 100)


class Command(BaseCommand):
    help = "Prueba las fórmulas financieras con los ejemplos de los PPT del curso (no toca la base de datos)."

    def handle(self, *args, **options):
        casos = []  # cada caso: (nombre, ppt, esperado, obtenido, tolerancia)

        # ----- Tasa nominal con capitalización (Unidad 1-07) -----
        interes = calcular_interes_compensatorio(5000, Decimal("0.06"), "NOMINAL", 180, "MENSUAL")
        casos.append(("Monto de 5,000 a TNA 6% cap. mensual, 6 meses", "U1-07 ej. 9", 5151.89, float(5000 + interes), 0.005))

        interes = calcular_interes_compensatorio(20000, Decimal("0.024"), "NOMINAL", 100, "DIARIA")
        casos.append(("Monto de 20,000 a TNM 0.2% cap. diaria, 100 días", "U1-07 ej. 10", 20133.77, float(20000 + interes), 0.005))

        interes = calcular_interes_compensatorio(500, Decimal("0.085"), "NOMINAL", 90, "MENSUAL")
        casos.append(("Interés de 500 a TNA 8.5% cap. mensual, 90 días", "U1-07 tarea 1", 10.70, float(interes), 0.005))

        interes = calcular_interes_compensatorio(600, Decimal("0.16"), "NOMINAL", 118, "DIARIA")
        casos.append(("Interés de 600 a TNA 16% (diaria), 118 días", "U1-07 tarea 2", 32.30, float(interes), 0.005))

        # ----- Conversión de tasas (Unidad 1-08) -----
        tep = tasa_efectiva_del_periodo(Decimal("0.08"), "NOMINAL", "TRIMESTRAL", 360)
        casos.append(("TEA de una TNA 8% cap. trimestral (%)", "U1-08 ej. 1", 8.243216, porcentaje(tep), 0.000001))

        tep = tasa_efectiva_del_periodo(Decimal("0.08"), "NOMINAL", "TRIMESTRAL", 180)
        casos.append(("TES de una TNA 8% cap. trimestral (%)", "U1-08 ej. 1b", 4.04, porcentaje(tep), 0.005))

        tep = tasa_efectiva_del_periodo(Decimal("0.18"), "NOMINAL", "QUINCENAL", 90)
        casos.append(("TET de una TNA 18% cap. quincenal (%)", "U1-08 ej. 3", 4.5852235, porcentaje(tep), 0.000001))

        tep = tasa_efectiva_del_periodo(Decimal("0.35"), "EFECTIVA", "MENSUAL", 45)
        casos.append(("TE a 45 días de una TEA 35% (%)", "U1-08 ej. 8", 3.822557081, porcentaje(tep), 0.00000001))

        interes = calcular_interes_compensatorio(5000, Decimal("0.06"), "EFECTIVA", 180, "MENSUAL")
        casos.append(("Monto de 5,000 a TEA 6%, un semestre", "U1-08 ej. 9", 5147.82, float(5000 + interes), 0.005))

        tes = tasa_efectiva_del_periodo(Decimal("0.06"), "EFECTIVA", "MENSUAL", 180)
        casos.append(("TES de una TEA 6% (%)", "U1-08 ej. 9b", 2.956301409, porcentaje(tes), 0.00000001))

        # ----- Método francés (Unidad 3-02, diapositivas 17-18) -----
        tes = tasa_efectiva_del_periodo(Decimal("0.09"), "EFECTIVA", "MENSUAL", 180)
        casos.append(("TES de una TEA 9% (%)", "U3-02 francés", 4.4030651, porcentaje(tes), 0.0000001))

        cuota = calcular_cuota_francesa(1440000, tes, 8)
        casos.append(("Cuota fija de 1,440,000 en 8 cuotas", "U3-02 francés", 217454.11, float(redondear_monto(cuota)), 0.005))

        casos.append(("Interés de la cuota 1", "U3-02 francés", 63404.14, float(redondear_monto(1440000 * tes)), 0.005))
        casos.append(("Amortización de la cuota 1", "U3-02 francés", 154049.98, float(redondear_monto(cuota - 1440000 * tes)), 0.005))
        casos.append(("Capital + interés del plazo de gracia total", "U3-02 ej. 3", 1503404.14, float(redondear_monto(1440000 * (1 + tes))), 0.005))

        # Cronograma completo del sistema: se pide una tasa cuyo mes de 30 días sea igual a la TES del PPT.
        tea_equivalente = (1 + tes) ** 12 - 1
        resultado = calcular_cronograma_frances(1440000, tea_equivalente, "EFECTIVA", 8, 0, "MENSUAL")
        saldos_ppt = [1285950.02, 1125117.13, 957202.65, 781894.79, 598868.02, 407782.45, 208283.27, 0.00]
        for fila, saldo_ppt in zip(resultado["cuotas"], saldos_ppt):
            nombre = "Saldo final de la cuota %d" % fila["num_cuota"]
            casos.append((nombre, "U3-02 francés", saldo_ppt, float(fila["saldo_capital_final"]), 0.05))

        # ----- Orden de imputación (Anexo A del enunciado) -----
        pago = imputar_pago(100, 30, 50, 200)
        casos.append(("Pago de 100: va 30 a la mora", "Anexo A", 30.0, float(pago["aplicado_mora"]), 0.0))
        casos.append(("Pago de 100: van 50 al interés", "Anexo A", 50.0, float(pago["aplicado_interes_compensatorio"]), 0.0))
        casos.append(("Pago de 100: van 20 al capital", "Anexo A", 20.0, float(pago["aplicado_capital"]), 0.0))

        # ----- Mostrar resultados -----
        malos = 0
        self.stdout.write("")
        self.stdout.write("%-52s %-14s %16s %16s  %s" % ("Ejemplo", "PPT", "Profesor", "Sistema", ""))
        self.stdout.write("-" * 110)
        for nombre, ppt, esperado, obtenido, tolerancia in casos:
            coincide = abs(esperado - obtenido) <= tolerancia
            if not coincide:
                malos += 1
            marca = "OK" if coincide else "MAL"
            self.stdout.write("%-52s %-14s %16.7f %16.7f  %s" % (nombre, ppt, esperado, obtenido + 0.0, marca))
        self.stdout.write("-" * 110)
        self.stdout.write("%d ejemplos, %d con diferencias." % (len(casos), malos))
