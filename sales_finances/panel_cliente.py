"""
Panel del cliente ("Mi cuenta").

Reúne en una sola pantalla:
  1. El próximo pago (cuánto y cuándo) con cuenta regresiva.
  2. La deuda total y el crédito disponible.
  3. Un calendario del mes con el día de corte y los días de pago.
  4. Los próximos 6 pagos, mes a mes.
  5. Un simulador "¿Puedo comprar?" que usa el MISMO cálculo que "Registrar venta".
"""
import calendar
import logging
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from .models import Cliente, CronogramaCuota, Mora, SolicitudCredito, Venta
from .utils_finance import (
    anterior_fecha_con_dia,
    calcular_cronograma_frances,
    calcular_interes_compensatorio,
    proxima_fecha_con_dia,
    redondear_monto,
)

CERO = Decimal("0.00")
logger = logging.getLogger(__name__)
MESES_CORTOS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "set", "oct", "nov", "dic"]
MESES_LARGOS = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio",
                "Agosto", "Setiembre", "Octubre", "Noviembre", "Diciembre"]
VENTANA_MESES = 6
MONTO_MAXIMO_SIMULACION = Decimal("1000000")


# ---------------------------------------------------------------------------
# Utilidades de fechas
# ---------------------------------------------------------------------------

def _fecha_local(fecha_hora):
    """Fecha local de un DateTimeField (con o sin zona horaria)."""
    if timezone.is_aware(fecha_hora):
        return timezone.localtime(fecha_hora).date()
    return fecha_hora.date()


def _sumar_meses(anio, mes, cantidad):
    indice = anio * 12 + (mes - 1) + cantidad
    return indice // 12, indice % 12 + 1


def _dia_en_mes(anio, mes, dia):
    """Fecha con ese día; si el mes es más corto, usa su último día."""
    return date(anio, mes, min(dia, calendar.monthrange(anio, mes)[1]))


def _etiqueta_fecha(fecha):
    return f"{fecha.day} {MESES_CORTOS[fecha.month - 1]}"


def _tasa_legible(cliente):
    porcentaje = ("%.2f" % (cliente.tasa_interes * 100)).rstrip("0").rstrip(".")
    tipo = "nominal" if cliente.tipo_tasa_interes == "NOMINAL" else "efectiva"
    return f"{porcentaje}% {tipo} anual"


# ---------------------------------------------------------------------------
# Reglas de negocio
# ---------------------------------------------------------------------------

def momento_de_corte(cliente, fecha):
    """Fecha y hora (de Lima) en que se cierra el ciclo."""
    return timezone.make_aware(datetime.combine(fecha, cliente.hora_corte))


def condiciones_de_venta(cliente, momento, tipo_pago):
    """
    Fecha de corte aplicable, días de gracia y primer vencimiento de una compra hecha en
    'momento' (fecha y hora; si solo llega una fecha, se toma el inicio de ese día).

    Reglas del enunciado:
    - Punto 5: entra en el ciclo si se hace ANTES de la fecha y hora de corte; si no,
      pasa al mes siguiente. Se paga en la FECHA DE PAGO pactada, posterior a ese corte.
    - Punto 4 (cuotas): los días entre la compra y esa fecha de pago son de gracia, y la
      primera cuota vence un mes después.
    Ejemplo del enunciado: compra 15/09, corte 20/09, pago 26/09 -> 11 días de gracia,
    primera cuota 26/10.

    IMPORTANTE: _procesar_registro_venta (views.py) usa esta misma función, así la cuota
    simulada coincide con la que se cobra al registrar la venta.
    """
    if isinstance(momento, datetime):
        momento = timezone.localtime(momento)
    else:
        momento = timezone.make_aware(datetime.combine(momento, time.min))
    hoy = momento.date()

    fecha_corte = proxima_fecha_con_dia(hoy, cliente.dia_corte)
    if momento >= momento_de_corte(cliente, fecha_corte):
        fecha_corte = proxima_fecha_con_dia(fecha_corte + timedelta(days=1), cliente.dia_corte)
    fecha_pago = proxima_fecha_con_dia(fecha_corte + timedelta(days=1), cliente.dia_pago)

    if tipo_pago == "CUOTAS":
        primera_cuota = proxima_fecha_con_dia(fecha_pago + timedelta(days=1), cliente.dia_pago)
        return fecha_corte, (fecha_pago - hoy).days, primera_cuota
    # A fin de mes no hay gracia: el interés corre desde la compra hasta la fecha de pago.
    return fecha_corte, 0, fecha_pago


def _obligaciones_pendientes(cliente):
    """
    Lista ordenada por fecha de todo lo que el cliente aún debe pagar (sin la mora).
    Cada obligación trae: fecha en que vence, monto (capital + interés), capital, interés,
    la venta, la fecha de compra y la fecha de corte del listado en que se cobra.
    La usan el panel del cliente y la pantalla de cobranza, para que ambos muestren
    exactamente los mismos montos.
    """
    obligaciones = []

    cuotas = (
        CronogramaCuota.objects.filter(venta__cliente=cliente)
        .exclude(estado="PAGADA")
        .exclude(venta__estado="ANULADA")
        .select_related("venta")
    )
    for cuota in cuotas:
        pendiente = redondear_monto(cuota.cuota_total - cuota.monto_pagado)
        if pendiente > 0:
            # Lo pendiente de la cuota cubre primero su interés y luego su capital.
            interes = min(pendiente, cuota.cuota_interes)
            obligaciones.append({
                "fecha": cuota.fecha_vencimiento,
                "monto": pendiente,
                "capital": redondear_monto(pendiente - interes),
                "interes": redondear_monto(interes),
                "tipo": "cuota",
                "objeto": cuota,
                "venta": cuota.venta,
                "fecha_compra": _fecha_local(cuota.venta.fecha_hora),
                # La cuota se cobra en el listado del último corte anterior a su vencimiento.
                "fecha_corte": anterior_fecha_con_dia(
                    cuota.fecha_vencimiento - timedelta(days=1), cliente.dia_corte),
                "descripcion": f"Cuota {cuota.num_cuota} de {cuota.venta.num_cuotas} · venta #{cuota.venta_id}",
            })

    ventas_fin_mes = Venta.objects.filter(cliente=cliente, tipo_pago="FIN_MES").exclude(
        estado__in=["PAGADA", "ANULADA"]
    )
    for venta in ventas_fin_mes:
        dias = max((venta.fecha_primer_vencimiento - _fecha_local(venta.fecha_hora)).days, 0)
        interes = calcular_interes_compensatorio(
            venta.monto_total, venta.tasa_interes_pactada, venta.tipo_tasa_interes_pactada, dias,
            venta.capitalizacion_pactada,
        )
        obligaciones.append({
            "fecha": venta.fecha_primer_vencimiento,
            "monto": redondear_monto(venta.monto_total + interes),
            "capital": redondear_monto(venta.monto_total),
            "interes": redondear_monto(interes),
            "tipo": "compra",
            "objeto": venta,
            "venta": venta,
            "fecha_compra": _fecha_local(venta.fecha_hora),
            "fecha_corte": venta.fecha_corte_aplicable,
            "descripcion": f"Compra a fin de mes · venta #{venta.id}",
        })

    return sorted(obligaciones, key=lambda o: o["fecha"])


def obligaciones_del_ciclo(cliente, hoy, obligaciones=None):
    """
    Lo que el cliente debe pagar AHORA (regla única para panel, cobranza y pagos):
    - si tiene pagos atrasados: todo lo atrasado (desde el más antiguo);
    - si no: lo que vence en su próxima fecha de pago.
    Nunca incluye las cuotas de meses futuros.
    Devuelve (del_ciclo, vencidas, futuras, fecha_referencia).
    """
    if obligaciones is None:
        obligaciones = _obligaciones_pendientes(cliente)
    vencidas = [o for o in obligaciones if o["fecha"] < hoy]
    futuras = [o for o in obligaciones if o["fecha"] >= hoy]
    if vencidas:
        return vencidas, vencidas, futuras, vencidas[0]["fecha"]
    fecha = futuras[0]["fecha"] if futuras else None
    return [o for o in futuras if o["fecha"] == fecha], vencidas, futuras, fecha


def _mora_pendiente(cliente):
    moras = Mora.objects.filter(cliente=cliente).exclude(estado="PAGADA")
    total = sum((m.interes_moratorio_calculado - m.interes_moratorio_pagado for m in moras), CERO)
    return redondear_monto(total)


def _opciones_de_cuotas(cliente):
    opciones = [{"valor": 1, "texto": "Fin de mes (1 pago)"}]
    for n in (2, 3, 6, 12):
        if n <= cliente.max_meses_credito:
            opciones.append({"valor": n, "texto": f"{n} cuotas"})
    return opciones


# ---------------------------------------------------------------------------
# Vistas
# ---------------------------------------------------------------------------

@login_required
def dashboard_cliente(request):
    cliente = Cliente.objects.filter(usuario=request.user).select_related("tienda").first()
    if cliente is None:
        # Quien se inscribió y aún no tiene crédito solo ve el estado de su solicitud.
        if SolicitudCredito.objects.filter(usuario=request.user).exclude(
                estado=SolicitudCredito.Estado.ACEPTADA).exists():
            return redirect("sales_finances:mi_solicitud")
        # Usuarios de la tienda o del sistema no tienen un perfil de cliente.
        return render(request, "sales_finances/dashboard_cliente.html", {"sin_cliente": True})

    ahora = timezone.localtime()
    hoy = ahora.date()
    from .services import actualizar_moras   # aquí, para evitar una importación circular
    actualizar_moras(cliente, hoy)
    obligaciones = _obligaciones_pendientes(cliente)
    mora = _mora_pendiente(cliente)

    vencidas = [o for o in obligaciones if o["fecha"] < hoy]
    futuras = [o for o in obligaciones if o["fecha"] >= hoy]

    fecha_pago = futuras[0]["fecha"] if futuras else (vencidas[-1]["fecha"] if vencidas else None)
    # Misma regla que cobranza y pagos: lo atrasado o, si no hay, lo que vence en la próxima fecha.
    a_cobrar, _, _, _ = obligaciones_del_ciclo(cliente, hoy, obligaciones)
    a_pagar = redondear_monto(sum((o["monto"] for o in a_cobrar), CERO) + mora)
    deuda_total = redondear_monto(sum((o["monto"] for o in obligaciones), CERO) + mora)

    en_mora = bool(vencidas) or mora > 0
    dias_restantes = (fecha_pago - hoy).days if fecha_pago else None
    dias_atraso = (hoy - vencidas[0]["fecha"]).days if vencidas else 0

    # Anillo de cuenta regresiva (circunferencia 314 = 2·π·50)
    if en_mora or dias_restantes is None:
        anillo_offset = 0
    else:
        anillo_offset = round(314 * (1 - min(dias_restantes, 30) / 30))

    # Crédito
    usado = cliente.saldo_utilizado
    disponible = cliente.credito_disponible
    porcentaje_usado = 0
    if cliente.limite_credito > 0:
        porcentaje_usado = min(int(usado / cliente.limite_credito * 100), 100)

    # Próximos pagos agrupados por mes (6 meses desde el mes del próximo pago)
    referencia = fecha_pago or hoy
    # Horizonte: lo bastante largo para mostrar todas las cuotas que el cliente puede simular.
    horizonte = min(max(VENTANA_MESES, cliente.max_meses_credito + 2), 40)
    meses = []
    for i in range(horizonte):
        anio, mes = _sumar_meses(referencia.year, referencia.month, i)
        meses.append({
            "clave": f"{anio}-{mes:02d}",
            "etiqueta": _etiqueta_fecha(_dia_en_mes(anio, mes, cliente.dia_pago)),
            "monto": CERO,
            "primera_fecha": None,
        })
    indice_mes = {m["clave"]: m for m in meses}
    for o in obligaciones:
        fecha = max(o["fecha"], date(referencia.year, referencia.month, 1))
        mes = indice_mes.get(f"{fecha.year}-{fecha.month:02d}")
        if mes:
            mes["monto"] += o["monto"]
            if mes["primera_fecha"] is None or o["fecha"] < mes["primera_fecha"]:
                mes["primera_fecha"] = o["fecha"]
    # La etiqueta muestra la fecha real del pago de ese mes (si lo hay); si no, el día de pago pactado.
    proximos_pagos = [
        {
            "clave": m["clave"],
            "etiqueta": _etiqueta_fecha(m["primera_fecha"]) if m["primera_fecha"] else m["etiqueta"],
            "monto": float(redondear_monto(m["monto"])),
        }
        for m in meses
    ]

    # Calendario didáctico: 3 meses desde el mes actual, con corte, pagos, atrasos y hoy
    pagos_por_dia = {}
    for o in obligaciones:
        pagos_por_dia[o["fecha"]] = pagos_por_dia.get(o["fecha"], CERO) + o["monto"]
    meses_calendario = []
    # Meses visibles al cargar: 3 como mínimo, o los que hagan falta para ver todos los pagos reales.
    ultimo_con_pago = 0
    for f in pagos_por_dia:
        ultimo_con_pago = max(ultimo_con_pago, (f.year - hoy.year) * 12 + f.month - hoy.month)
    meses_visibles = max(3, ultimo_con_pago + 1)
    for i in range(horizonte):
        anio_cal, mes_cal = _sumar_meses(hoy.year, hoy.month, i)
        dia_corte = _dia_en_mes(anio_cal, mes_cal, cliente.dia_corte)
        dia_pago_pactado = _dia_en_mes(anio_cal, mes_cal, cliente.dia_pago)
        semanas = []
        for semana in calendar.monthcalendar(anio_cal, mes_cal):
            fila = []
            for dia in semana:
                if not dia:
                    fila.append({"dia": 0})
                    continue
                fecha = date(anio_cal, mes_cal, dia)
                monto = pagos_por_dia.get(fecha)
                if monto and fecha < hoy:
                    tipo = "vencido"
                elif monto:
                    tipo = "pago"
                elif fecha == dia_corte:
                    tipo = "corte"
                elif fecha == dia_pago_pactado:
                    tipo = "pactado"
                else:
                    tipo = ""
                fila.append({
                    "dia": dia, "iso": fecha.isoformat(), "tipo": tipo, "hoy": fecha == hoy,
                    "corte": fecha == dia_corte,
                    "titulo": (f"Pago de S/ {monto:.2f}" if monto else
                               "Día de corte" if fecha == dia_corte else
                               "Día de pago pactado" if fecha == dia_pago_pactado else ""),
                })
            semanas.append(fila)
        pagos_mes = sorted(((f, m) for f, m in pagos_por_dia.items() if f.year == anio_cal and f.month == mes_cal))
        meses_calendario.append({
            "clave": f"{anio_cal}-{mes_cal:02d}",
            "oculto": i >= meses_visibles,
            "titulo": f"{MESES_LARGOS[mes_cal - 1]} {anio_cal}",
            "semanas": semanas,
            "pagos": [{"etiqueta": _etiqueta_fecha(f), "monto": m, "vencido": f < hoy} for f, m in pagos_mes],
            "corte": _etiqueta_fecha(dia_corte),
        })

    # ¿Cuándo pagaría una compra hecha hoy? (mismas reglas que "Registrar venta")
    corte_hoy, _, venc_fin_mes = condiciones_de_venta(cliente, ahora, "FIN_MES")
    _, gracia_cuotas, primera_cuota = condiciones_de_venta(cliente, ahora, "CUOTAS")
    compra_hoy = {
        "hoy": _etiqueta_fecha(hoy),
        "corte": _etiqueta_fecha(corte_hoy),
        "fin_mes": _etiqueta_fecha(venc_fin_mes),
        "primera_cuota": _etiqueta_fecha(primera_cuota),
        "dias_gracia": gracia_cuotas,
        "puede_cuotas": cliente.max_meses_credito >= 2,
    }

    ultimas_ventas = Venta.objects.filter(cliente=cliente).order_by("-fecha_hora")[:5]

    return render(request, "sales_finances/dashboard_cliente.html", {
        "cliente": cliente,
        "hoy": hoy,
        "fecha_pago": fecha_pago,
        "fecha_pago_texto": (f"{fecha_pago.day} de {MESES_LARGOS[fecha_pago.month - 1].lower()}"
                             if fecha_pago else ""),
        "a_pagar": a_pagar,
        "cantidad_a_pagar": len(a_cobrar),
        "mora": mora,
        "deuda_total": deuda_total,
        "cantidad_pendiente": len(obligaciones),
        "en_mora": en_mora,
        "dias_restantes": dias_restantes,
        "dias_atraso": dias_atraso,
        "anillo_offset": anillo_offset,
        "disponible": disponible,
        "porcentaje_usado": porcentaje_usado,
        "meses_calendario": meses_calendario,
        "meses_visibles": meses_visibles,
        "compra_hoy": compra_hoy,
        "dia_corte": cliente.dia_corte,
        "dia_pago": cliente.dia_pago,
        "opciones_cuotas": _opciones_de_cuotas(cliente),
        "tasa_texto": _tasa_legible(cliente),
        "ultimas_ventas": ultimas_ventas,
        # Datos para el JavaScript: se pasan como listas/dicts de Python,
        # json_script se encarga de convertirlos (sin json.dumps previo).
        "panel_datos": {
            "proximosPagos": proximos_pagos,
            "limite": float(cliente.limite_credito),
            "usado": float(usado),
            "disponible": float(disponible),
        },
    })


def _respuesta_json_segura(vista):
    """Si algo falla al simular, responde JSON con el motivo en vez de una página de error."""
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        try:
            return vista(request, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - se informa el error al usuario y se registra
            logger.exception("Error en el simulador de compra")
            return JsonResponse({
                "ok": False,
                "titulo": "No se pudo simular",
                "mensaje": f"Error interno del servidor ({type(exc).__name__}: {exc}).",
            })
    return envoltura


@login_required
@_respuesta_json_segura
def simular_compra(request):
    """Devuelve en JSON cuánto pagaría el cliente por una compra hipotética hecha hoy."""
    cliente = Cliente.objects.filter(usuario=request.user).first()
    if cliente is None:
        return JsonResponse({"ok": False, "mensaje": "Tu usuario no está vinculado a un cliente."}, status=404)

    try:
        monto = Decimal(request.GET.get("monto", "0")).quantize(Decimal("0.01"))
        cuotas = int(request.GET.get("cuotas", "1"))
    except (InvalidOperation, ValueError):
        return JsonResponse({"ok": False, "mensaje": "Revisa el monto y el número de cuotas."}, status=400)

    if monto <= 0:
        return JsonResponse({"ok": True, "vacio": True, "pagos": []})
    if monto > MONTO_MAXIMO_SIMULACION or cuotas < 1:
        return JsonResponse({"ok": False, "mensaje": "Revisa el monto y el número de cuotas."}, status=400)

    disponible = cliente.credito_disponible
    if monto > disponible:
        faltante = redondear_monto(monto - disponible)
        return JsonResponse({
            "ok": False,
            "titulo": "Supera tu crédito disponible",
            "mensaje": f"Te faltan S/ {faltante:.2f}. Paga tu cuota para liberar crédito o prueba un monto menor.",
        })
    if cuotas > 1 and cuotas > cliente.max_meses_credito:
        return JsonResponse({
            "ok": False,
            "titulo": "Demasiadas cuotas",
            "mensaje": f"Tu crédito permite hasta {cliente.max_meses_credito} cuotas.",
        })

    ahora = timezone.localtime()
    hoy = ahora.date()
    tasa, tipo_tasa = cliente.tasa_interes, cliente.tipo_tasa_interes

    if cuotas == 1:
        _, _, vencimiento = condiciones_de_venta(cliente, ahora, "FIN_MES")
        dias = max((vencimiento - hoy).days, 0)
        interes = calcular_interes_compensatorio(monto, tasa, tipo_tasa, dias, cliente.capitalizacion)
        pagos = [{"fecha": vencimiento.isoformat(), "etiqueta": _etiqueta_fecha(vencimiento),
                  "monto": float(redondear_monto(monto + interes))}]
        interes_total = interes
        dias_gracia = 0
    else:
        _, dias_gracia, vencimiento = condiciones_de_venta(cliente, ahora, "CUOTAS")
        resultado = calcular_cronograma_frances(
            monto_capital=monto, tasa=tasa, tipo_tasa=tipo_tasa,
            num_cuotas=cuotas, dias_gracia=dias_gracia, capitalizacion=cliente.capitalizacion,
        )
        pagos = []
        fecha = vencimiento
        for cuota in resultado["cuotas"]:
            pagos.append({"fecha": fecha.isoformat(), "etiqueta": _etiqueta_fecha(fecha),
                          "monto": float(cuota["cuota_total"])})
            fecha = proxima_fecha_con_dia(fecha + timedelta(days=1), cliente.dia_pago)
        interes_total = sum((c["cuota_total"] for c in resultado["cuotas"]), CERO) - monto

    return JsonResponse({
        "ok": True,
        "cuotas": cuotas,
        "pagos": pagos,
        "interes_total": float(redondear_monto(interes_total)),
        "dias_gracia": dias_gracia,
        "credito_restante": float(redondear_monto(disponible - monto)),
    })
