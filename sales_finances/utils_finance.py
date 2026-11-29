"""
FÓRMULAS FINANCIERAS DE CREDILOCAL
==================================

Todas las fórmulas del curso SI642 que usa el sistema están en ESTE archivo.
Cada fórmula dice de qué PPT sale (unidad y diapositiva) para poder explicarla.

Convenciones obligatorias (Anexo A del enunciado del trabajo final):
  * Año comercial de 360 días y mes comercial de 30 días.
  * Dinero con 2 decimales; tasas con 7 decimales o más (aquí las tasas no se redondean).
  * Orden de imputación de un pago: primero mora, luego interés compensatorio, luego capital.

Resumen de las fórmulas (las letras son las mismas que usa el profesor):

  1) Tasa nominal -> efectiva del período    TEP = (1 + TN/m)^n - 1            [U1-08, diapositiva 9]
  2) Tasa efectiva -> efectiva de otro plazo TEP2 = (1 + TEP1)^(n2/n1) - 1     [U1-08, diapositiva 34]
  3) Interés de un período                   I = C * TEP                       [U1-07, diapositiva 18]
  4) Cuota fija del método francés           R = C * TEP*(1+TEP)^n / ((1+TEP)^n - 1)   [U3-02, diapositiva 15]
  5) Interés y amortización de cada cuota    I = TEP * SI  ;  A = R - I        [U3-02, diapositiva 16]
  6) Plazo de gracia total (capitaliza)      nuevo capital = C + interés       [U3-02, diapositivas 22-23]
  7) Orden de imputación del pago            mora -> interés -> capital        [Anexo A del enunciado]
"""
import calendar
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

# ---------------------------------------------------------------------------
# Constantes (convenciones del Anexo A)
# ---------------------------------------------------------------------------
DIAS_DEL_ANIO = Decimal("360")
DIAS_DEL_MES = Decimal("30")
UNO = Decimal("1")
CERO = Decimal("0")

# "m" de la fórmula: cuántas veces se capitaliza la tasa nominal en UN AÑO.
# Es el mismo cuadro del campo "Capitalización" del formulario de clientes.
PERIODOS_POR_ANIO = {
    "DIARIA": 360,
    "QUINCENAL": 24,
    "MENSUAL": 12,
    "BIMESTRAL": 6,
    "TRIMESTRAL": 4,
    "SEMESTRAL": 2,
    "ANUAL": 1,
}


def a_decimal(numero):
    """Convierte cualquier número a Decimal sin perder exactitud."""
    return Decimal(str(numero))


def redondear_monto(valor):
    """El dinero siempre se redondea a 2 decimales (Anexo A)."""
    valor = a_decimal(valor)
    return valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------------------
# FÓRMULAS 1 y 2: pasar la tasa del cliente a la tasa efectiva de un plazo
# ---------------------------------------------------------------------------
def tasa_efectiva_del_periodo(tasa, tipo_tasa, capitalizacion, dias):
    """
    Devuelve la TEP: la tasa efectiva que corresponde a "dias" días.
    La tasa del cliente siempre es ANUAL (TNA o TEA) y llega como decimal (0.12 = 12 %).

    Caso NOMINAL  [PPT Unidad 1-08, diapositiva 9]:
        TEP = (1 + TN/m)^n - 1
          TN = tasa nominal anual
          m  = veces que se capitaliza en un año   (mensual = 12, diaria = 360, ...)
          n  = veces que se capitaliza en "dias"   (n = dias / (360/m))

    Caso EFECTIVA [PPT Unidad 1-08, diapositivas 34 y 36]:
        TEP2 = (1 + TEP1)^(n2/n1) - 1
        Con TEP1 = TEA (360 días) y TEP2 = los días pedidos:
        TEP = (1 + TEA)^(dias/360) - 1

    Si no se indica la capitalización se asume DIARIA (norma del curso, Unidad 1-07, diapositiva 23).
    """
    tasa = a_decimal(tasa)
    dias = a_decimal(dias)

    if tipo_tasa == "NOMINAL":
        m = Decimal(PERIODOS_POR_ANIO.get(capitalizacion, 360))
        tasa_por_periodo = tasa / m                 # i' = TN / m
        dias_de_un_periodo = DIAS_DEL_ANIO / m      # cuántos días dura cada capitalización
        n = dias / dias_de_un_periodo               # cuántas capitalizaciones caben en "dias"
        tep = (UNO + tasa_por_periodo) ** n - UNO
    else:
        tep = (UNO + tasa) ** (dias / DIAS_DEL_ANIO) - UNO

    return tep


# ---------------------------------------------------------------------------
# FÓRMULA 3: interés de un período
# ---------------------------------------------------------------------------
def calcular_interes_compensatorio(monto_capital, tasa, tipo_tasa, dias_transcurridos, capitalizacion="DIARIA"):
    """
    Interés compensatorio por los días entre la compra y el pago.
        I = C * TEP        (porque TEP = I / C, PPT Unidad 1-07, diapositiva 18)
    """
    tep = tasa_efectiva_del_periodo(tasa, tipo_tasa, capitalizacion, dias_transcurridos)
    interes = a_decimal(monto_capital) * tep
    return redondear_monto(interes)


def calcular_interes_moratorio(monto_vencido, tasa_moratoria, tipo_tasa, dias_mora, capitalizacion="DIARIA"):
    """
    Interés moratorio por los días de atraso. Es la misma fórmula del interés compensatorio,
    pero con la tasa moratoria pactada y los días que pasaron después de la fecha de pago.
        I = C * TEP
    """
    tep = tasa_efectiva_del_periodo(tasa_moratoria, tipo_tasa, capitalizacion, dias_mora)
    interes = a_decimal(monto_vencido) * tep
    return redondear_monto(interes)


# ---------------------------------------------------------------------------
# FÓRMULA 4: cuota fija del método francés
# ---------------------------------------------------------------------------
def calcular_cuota_francesa(capital, tep, num_cuotas):
    """
    Método francés: todas las cuotas son iguales [PPT Unidad 3-02, diapositiva 15]:

        R = C * [ TEP * (1 + TEP)^n ] / [ (1 + TEP)^n - 1 ]

          R   = cuota fija
          C   = capital que se financia
          TEP = tasa efectiva de cada período de pago (aquí, un mes de 30 días)
          n   = número de cuotas

    El corchete se llama "factor de recuperación del capital" (FRC, PPT Unidad 2-02, diapositiva 19).
    """
    capital = a_decimal(capital)

    # Si la tasa fuera 0 la fórmula divide entre cero: la cuota es simplemente capital / n.
    if tep == CERO:
        return capital / num_cuotas

    potencia = (UNO + tep) ** num_cuotas            # (1 + TEP)^n
    factor = (tep * potencia) / (potencia - UNO)    # FRC
    cuota = capital * factor
    return cuota


# ---------------------------------------------------------------------------
# FÓRMULAS 5 y 6: plan de pagos por el método francés (con gracia total)
# ---------------------------------------------------------------------------
def calcular_cronograma_frances(monto_capital, tasa, tipo_tasa, num_cuotas, dias_gracia=0, capitalizacion="DIARIA"):
    """
    Arma el cronograma de pagos con el método francés vencido, meses de 30 días.

    Pasos:
      1) TEP mensual = tasa efectiva de 30 días.
      2) Plazo de gracia total [PPT Unidad 3-02, diapositivas 22-23]: si la compra se hace antes
         del primer vencimiento, los días de gracia generan interés y ese interés se SUMA al capital
         (la deuda se capitaliza) ANTES de calcular la cuota. Así lo pide el enunciado.
      3) Cuota fija R con la fórmula del método francés.
      4) Por cada cuota [PPT Unidad 3-02, diapositiva 16]:
            interés        I = TEP * saldo inicial
            amortización   A = R - I
            saldo final      = saldo inicial - A
    """
    capital_original = a_decimal(monto_capital)

    # Paso 1: tasa efectiva de un mes (30 días)
    tep_mensual = tasa_efectiva_del_periodo(tasa, tipo_tasa, capitalizacion, DIAS_DEL_MES)

    # Paso 2: interés del plazo de gracia, que se capitaliza
    if dias_gracia > 0:
        interes_gracia = calcular_interes_compensatorio(capital_original, tasa, tipo_tasa, dias_gracia, capitalizacion)
    else:
        interes_gracia = CERO
    capital_capitalizado = capital_original + interes_gracia

    resultado = {
        "capital_original": redondear_monto(capital_original),
        "dias_gracia": dias_gracia,
        "interes_periodo_gracia": redondear_monto(interes_gracia),
        "capital_capitalizado": redondear_monto(capital_capitalizado),
        "cuotas": [],
    }
    if num_cuotas == 0:
        return resultado

    # Paso 3: cuota fija
    cuota_fija = calcular_cuota_francesa(capital_capitalizado, tep_mensual, num_cuotas)

    # Paso 4: una fila por cada cuota
    saldo = capital_capitalizado
    for numero in range(1, num_cuotas + 1):
        interes = saldo * tep_mensual
        amortizacion = cuota_fija - interes
        saldo_final = saldo - amortizacion
        resultado["cuotas"].append({
            "num_cuota": numero,
            "dias_periodo": 30,
            "saldo_capital_inicial": redondear_monto(saldo),
            "cuota_capital": redondear_monto(amortizacion),
            "cuota_interes": redondear_monto(interes),
            "cuota_total": redondear_monto(cuota_fija),
            "saldo_capital_final": redondear_monto(saldo_final) + CERO,  # "+ CERO" evita mostrar -0.00
        })
        saldo = saldo_final

    return resultado


# ---------------------------------------------------------------------------
# FÓRMULA 7: orden de imputación de un pago
# ---------------------------------------------------------------------------
def imputar_pago(monto_pagado, mora_pendiente, interes_pendiente, capital_pendiente):
    """
    Reparte un pago en este orden (Anexo A del enunciado):
        1.º mora   2.º interés compensatorio   3.º capital
    Cada concepto se paga hasta lo que se debe; lo que sobra pasa al siguiente.
    """
    mora_pendiente = a_decimal(mora_pendiente)
    interes_pendiente = a_decimal(interes_pendiente)
    capital_pendiente = a_decimal(capital_pendiente)
    dinero_disponible = a_decimal(monto_pagado)

    aplicado_mora = min(dinero_disponible, mora_pendiente)
    dinero_disponible = dinero_disponible - aplicado_mora

    aplicado_interes = min(dinero_disponible, interes_pendiente)
    dinero_disponible = dinero_disponible - aplicado_interes

    aplicado_capital = min(dinero_disponible, capital_pendiente)

    return {
        "aplicado_mora": redondear_monto(aplicado_mora),
        "aplicado_interes_compensatorio": redondear_monto(aplicado_interes),
        "aplicado_capital": redondear_monto(aplicado_capital),
    }


# ---------------------------------------------------------------------------
# Fechas (no son fórmulas financieras, pero el plan de pagos las necesita)
# ---------------------------------------------------------------------------
def _fecha_en_mes(anio, mes, dia):
    """Fecha con ese día; si el mes no lo tiene (29/30/31), se usa el último día del mes."""
    ultimo_dia_del_mes = calendar.monthrange(anio, mes)[1]
    dia = int(dia)
    if dia < 1:
        dia = 1
    if dia > ultimo_dia_del_mes:
        dia = ultimo_dia_del_mes
    return date(anio, mes, dia)


def anterior_fecha_con_dia(hasta, dia):
    """Devuelve la última fecha que cae en "dia", sin pasarse de "hasta" (inclusive)."""
    candidato = _fecha_en_mes(hasta.year, hasta.month, dia)
    if candidato <= hasta:
        return candidato
    if hasta.month == 1:
        return _fecha_en_mes(hasta.year - 1, 12, dia)
    return _fecha_en_mes(hasta.year, hasta.month - 1, dia)


def proxima_fecha_con_dia(desde, dia):
    """
    Devuelve la próxima fecha (en el mismo mes o en el siguiente) que cae en "dia".
    Si el mes no tiene ese día (ej.: 31 de abril, 30 de febrero) se usa el último día del mes.
    """
    candidato = _fecha_en_mes(desde.year, desde.month, dia)
    if candidato >= desde:
        return candidato

    # El día ya pasó este mes: se usa el mes siguiente.
    if desde.month == 12:
        anio_siguiente = desde.year + 1
        mes_siguiente = 1
    else:
        anio_siguiente = desde.year
        mes_siguiente = desde.month + 1
    return _fecha_en_mes(anio_siguiente, mes_siguiente, dia)
