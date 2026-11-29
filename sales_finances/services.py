"""
Mora y listados de pago (puntos 5 y 6 del enunciado).

- actualizar_moras:     calcula la mora al día de hoy (compras a fin de mes y cuotas).
- sincronizar_cliente:  además genera o actualiza los listados cuyo corte ya pasó.
- generar_corte:        lo mismo para todos los clientes (lo usa el comando generar_corte).
- cerrar_listados:      después de un pago, deja como constancia los listados pagados.

Los listados no dependen del día en que se abra la pantalla: siempre llevan la fecha de
corte real, incluyen solo lo que entró hasta ese corte y calculan el interés hasta la
fecha de pago pactada. Solo la mora cambia con los días de atraso.
"""
from datetime import date, datetime, time
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .models import Cliente, EstadoCuenta, EstadoCuentaDetalle, Mora, Tienda, Venta
from .panel_cliente import _obligaciones_pendientes, momento_de_corte
from .utils_finance import calcular_interes_moratorio, redondear_monto

CERO = Decimal("0.00")


def _como_momento(valor):
    """None = ahora. Una fecha pasada (sin hora) se toma al final de ese día."""
    ahora = timezone.localtime()
    if valor is None:
        return ahora
    if isinstance(valor, datetime):
        return timezone.localtime(valor)
    if isinstance(valor, date) and valor < ahora.date():
        return timezone.make_aware(datetime.combine(valor, time.max))
    return ahora


def _sumar(valores):
    return redondear_monto(sum(valores, CERO))


def _dias(cantidad):
    return f"{cantidad} día" if cantidad == 1 else f"{cantidad} días"


def _tasa(tasa, tipo, capitalizacion):
    porcentaje = format((tasa * 100).normalize(), "f")
    if tipo == "NOMINAL":
        return f"{porcentaje} % nominal anual, capitalización {capitalizacion.lower()}"
    return f"{porcentaje} % efectiva anual"


# ---------------------------------------------------------------------------
# Mora
# ---------------------------------------------------------------------------

def _condiciones_mora(venta):
    return (venta.tasa_moratoria_pactada, venta.tipo_tasa_moratoria_pactada, venta.capitalizacion_pactada)


def _estado_mora(mora):
    if 0 < mora.interes_moratorio_calculado <= mora.interes_moratorio_pagado:
        return "PAGADA"
    return "PARCIAL" if mora.interes_moratorio_pagado > 0 else "PENDIENTE"


def _guardar_mora(cliente, obligacion, hoy, dias, interes):
    """Crea la mora o actualiza la que ya existe. Devuelve 'creada', 'actualizada' o None."""
    venta = obligacion["venta"]
    origen = {"cuota": obligacion["objeto"]} if obligacion["tipo"] == "cuota" else {"venta": venta}
    mora = Mora.objects.filter(cliente=cliente, **origen).first()
    creada = mora is None
    if creada:
        mora = Mora(cliente=cliente, **origen)

    valores = {
        "fecha_inicio_mora": obligacion["fecha"],
        "fecha_calculo": hoy,
        "dias_mora": dias,
        # Es el pago completo que debió hacerse en esa fecha (capital + interés), sin mora anterior.
        "saldo_capital_vencido": obligacion["monto"],
        "tasa_moratoria_aplicada": venta.tasa_moratoria_pactada,
        "interes_moratorio_calculado": interes,
    }
    cambio = creada or any(getattr(mora, campo) != valor for campo, valor in valores.items())
    if not cambio:
        return None
    for campo, valor in valores.items():
        setattr(mora, campo, valor)
    mora.estado = _estado_mora(mora)
    mora.save()
    return "creada" if creada else "actualizada"


@transaction.atomic
def actualizar_moras(cliente, hoy):
    """
    Recalcula la mora de todo lo vencido, con los días reales de atraso hasta 'hoy'.

    El enunciado pide el interés moratorio "del pago total que debería haber sido en una
    fecha determinada". Por eso lo que vencía el mismo día, con la misma tasa, se calcula
    junto; luego se reparte entre sus compras y cuotas, y los céntimos del redondeo se
    ajustan en la de mayor monto.
    """
    grupos = {}
    for o in _obligaciones_pendientes(cliente):
        if o["fecha"] < hoy:
            grupos.setdefault((o["fecha"], *_condiciones_mora(o["venta"])), []).append(o)

    creadas = actualizadas = 0
    for (vencimiento, tasa, tipo, capitalizacion), obligaciones in grupos.items():
        dias = (hoy - vencimiento).days

        def interes_de(monto):
            return calcular_interes_moratorio(monto, tasa, tipo, dias, capitalizacion)

        intereses = [interes_de(o["monto"]) for o in obligaciones]
        mayor = max(range(len(obligaciones)), key=lambda i: obligaciones[i]["monto"])
        intereses[mayor] += interes_de(_sumar(o["monto"] for o in obligaciones)) - _sumar(intereses)

        for o, interes in zip(obligaciones, intereses):
            resultado = _guardar_mora(cliente, o, hoy, dias, interes)
            creadas += resultado == "creada"
            actualizadas += resultado == "actualizada"
            if o["tipo"] == "cuota" and o["objeto"].estado != "MORA":
                o["objeto"].estado = "MORA"
                o["objeto"].save(update_fields=["estado"])
            if o["venta"].estado != "MORA":
                Venta.objects.filter(pk=o["venta"].pk).update(estado="MORA")
    return creadas, actualizadas


# ---------------------------------------------------------------------------
# Listado de pago (estado de cuenta)
# ---------------------------------------------------------------------------

def _items_de_obligacion(o):
    """Ítems del listado: la compra y su interés, o la cuota que vence."""
    venta, compra, vence = o["venta"], f"{o['fecha_compra']:%d/%m/%Y}", f"{o['fecha']:%d/%m/%Y}"
    if o["tipo"] == "cuota":
        cuota = o["objeto"]
        return [{
            "tipo_item": "CUOTA", "venta_id": venta.pk, "cuota_id": cuota.pk, "mora_id": None,
            "descripcion": (f"Compra del {compra} · venta #{venta.pk} · cuota {cuota.num_cuota} de {venta.num_cuotas}, "
                            f"vence el {vence} (capital S/ {o['capital']:.2f} + interés S/ {o['interes']:.2f})"),
            "monto": o["monto"],
        }]
    tasa = _tasa(venta.tasa_interes_pactada, venta.tipo_tasa_interes_pactada, venta.capitalizacion_pactada)
    base = {"venta_id": venta.pk, "cuota_id": None, "mora_id": None}
    return [
        {**base, "tipo_item": "COMPRA", "monto": o["capital"],
         "descripcion": f"Compra del {compra} · venta #{venta.pk}, vence el {vence}"},
        {**base, "tipo_item": "INTERES_COMP", "monto": o["interes"],
         "descripcion": (f"Interés de la venta #{venta.pk} · {_dias((o['fecha'] - o['fecha_compra']).days)} "
                         f"(del {compra} al {vence}) · {tasa}")},
    ]


def _items_de_mora(cliente, obligaciones):
    """Un ítem 'Intereses por mora' por cada fecha de pago incumplida (y tasa pactada)."""
    moras = {}
    for m in Mora.objects.filter(cliente=cliente).exclude(estado="PAGADA"):
        moras[("cuota", m.cuota_id) if m.cuota_id else ("compra", m.venta_id)] = m

    grupos = {}
    for o in obligaciones:
        mora = moras.get((o["tipo"], o["objeto"].pk))
        if mora:
            grupos.setdefault((o["fecha"], *_condiciones_mora(o["venta"])), []).append(mora)

    items = []
    for (vencimiento, *condiciones), grupo in sorted(grupos.items(), key=lambda g: g[0][0]):
        items.append({
            "tipo_item": "MORA", "venta_id": None, "cuota_id": None,
            "mora_id": grupo[0].pk if len(grupo) == 1 else None,
            "descripcion": (f"Intereses por mora · pago de S/ {_sumar(m.saldo_capital_vencido for m in grupo):.2f} "
                            f"que vencía el {vencimiento:%d/%m/%Y} · {_dias(grupo[0].dias_mora)} de atraso "
                            f"· {_tasa(*condiciones)}"),
            "monto": _sumar(m.interes_moratorio_calculado - m.interes_moratorio_pagado for m in grupo),
        })
    return items


CAMPOS_ITEM = ("tipo_item", "venta_id", "cuota_id", "mora_id", "descripcion", "monto")


def _guardar_listado(cliente, corte, fecha_pago, obligaciones, hoy):
    """
    Crea o actualiza el listado de ese corte. Devuelve (listado, creado, cambió).
    Incluye lo que entró hasta ese corte y sigue pendiente, ordenado por fecha de compra.
    """
    incluidas = sorted(
        (o for o in obligaciones if o["fecha_corte"] <= corte),
        key=lambda o: (o["venta"].fecha_hora, o["venta"].pk, o["fecha"]),
    )
    propias = [o for o in incluidas if o["fecha_corte"] == corte]
    anteriores = [o for o in incluidas if o["fecha_corte"] < corte]
    items_mora = _items_de_mora(cliente, incluidas)
    items = [item for o in incluidas for item in _items_de_obligacion(o)] + items_mora

    valores = {
        "tienda_id": cliente.tienda_id,
        "fecha_pago_pactada": fecha_pago,
        "saldo_anterior": _sumar(o["monto"] for o in anteriores),
        "cargos_nuevos": _sumar(o["capital"] for o in propias),
        "interes_compensatorio": _sumar(o["interes"] for o in propias),
        "interes_moratorio": _sumar(i["monto"] for i in items_mora),
        "estado": "VENCIDO" if fecha_pago < hoy else "GENERADO",
    }
    valores["total_a_pagar"] = _sumar(
        valores[c] for c in ("saldo_anterior", "cargos_nuevos", "interes_compensatorio", "interes_moratorio"))

    listado = EstadoCuenta.objects.filter(cliente=cliente, fecha_corte=corte).first()
    creado = listado is None
    if creado:
        listado = EstadoCuenta(cliente=cliente, fecha_corte=corte)
    elif listado.estado == "PAGADO":
        return listado, False, False      # ya es una constancia: no se modifica

    cambio = creado or any(getattr(listado, campo) != valor for campo, valor in valores.items())
    if cambio:
        for campo, valor in valores.items():
            setattr(listado, campo, valor)
        listado.save()

    nuevos = [tuple(item[c] for c in CAMPOS_ITEM) for item in items]
    if list(listado.detalles_estado_cuenta.order_by("id").values_list(*CAMPOS_ITEM)) != nuevos:
        listado.detalles_estado_cuenta.all().delete()
        for item in items:
            EstadoCuentaDetalle.objects.create(estado_cuenta=listado, **item)
        cambio = True
    return listado, creado, cambio


def _sincronizar(cliente, ahora):
    hoy = ahora.date()
    moras = actualizar_moras(cliente, hoy)
    obligaciones = _obligaciones_pendientes(cliente)

    # Cada corte que ya pasó (fecha y hora) y que aún tiene algo pendiente necesita su listado.
    ciclos = {}
    for o in obligaciones:
        if ahora >= momento_de_corte(cliente, o["fecha_corte"]):
            ciclos[o["fecha_corte"]] = max(o["fecha"], ciclos.get(o["fecha_corte"], o["fecha"]))
    resultados = [
        _guardar_listado(cliente, corte, fecha_pago, obligaciones, hoy)
        for corte, fecha_pago in sorted(ciclos.items())
    ]
    return moras, resultados


@transaction.atomic
def sincronizar_cliente(cliente, momento=None):
    """Pone al día la mora y los listados del cliente. Devuelve sus listados por pagar, por fecha."""
    _, resultados = _sincronizar(cliente, _como_momento(momento))
    return [listado for listado, _, _ in resultados]


def cerrar_listados(cliente, listados, momento=None):
    """
    Después de un pago: el listado sin nada pendiente queda PAGADO, con el detalle que se
    cobró (incluida la mora). El que aún tiene algo pendiente se vuelve a calcular.
    """
    hoy = _como_momento(momento).date()
    obligaciones = _obligaciones_pendientes(cliente)
    for listado in listados:
        if any(o["fecha_corte"] <= listado.fecha_corte for o in obligaciones):
            _guardar_listado(cliente, listado.fecha_corte, listado.fecha_pago_pactada, obligaciones, hoy)
        else:
            listado.estado = "PAGADO"
            listado.save(update_fields=["estado"])


def generar_corte(tienda=None, fecha_corte=None):
    """
    Pone al día la mora y los listados de los clientes activos.

    Args:
        tienda: solo esa tienda. Si es None, todas las tiendas activas.
        fecha_corte: momento del proceso (fecha, o fecha y hora). Si es None, ahora.
                     NO es la fecha que llevará el listado: esa siempre es el corte de cada cliente.
    """
    ahora = _como_momento(fecha_corte)
    clientes = Cliente.objects.filter(activo=True).select_related("tienda")
    if tienda is None:
        clientes = clientes.filter(tienda__in=Tienda.objects.filter(activo=True))
    else:
        clientes = clientes.filter(tienda=tienda)

    moras_creadas = moras_actualizadas = creados = actualizados = 0
    with transaction.atomic():
        for cliente in clientes:
            (nuevas, cambiadas), resultados = _sincronizar(cliente, ahora)
            moras_creadas += nuevas
            moras_actualizadas += cambiadas
            creados += sum(creado for _, creado, _ in resultados)
            actualizados += sum(cambio and not creado for _, creado, cambio in resultados)

    return {
        "moras_creadas": moras_creadas,
        "moras_actualizadas": moras_actualizadas,
        "estados_cuenta_generados": creados + actualizados,
        "estados_cuenta_creados": creados,
        "estados_cuenta_actualizados": actualizados,
    }
