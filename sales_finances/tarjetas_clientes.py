"""
Datos para la lista de clientes en tarjetas: estado de cobranza, crédito usado,
próximo pago y tasa pactada. Usa las mismas obligaciones que el panel del cliente,
así los montos coinciden en todas las pantallas.
"""
from decimal import Decimal

from .panel_cliente import MESES_CORTOS, _obligaciones_pendientes
from .utils_finance import redondear_monto

CERO = Decimal("0.00")
DIAS_VENCE_PRONTO = 7

ESTILOS = {
    "ok":     {"tono": "#059669", "chip_bg": "#d1fae5", "chip_fg": "#065f46"},
    "pronto": {"tono": "#d97706", "chip_bg": "#fef3c7", "chip_fg": "#92400e"},
    "mora":   {"tono": "#dc2626", "chip_bg": "#fee2e2", "chip_fg": "#991b1b"},
    "libre":  {"tono": "#64748b", "chip_bg": "#e2e8f0", "chip_fg": "#334155"},
}


def soles(valor):
    return f"S/ {redondear_monto(valor):,.2f}"


def _fecha_corta(fecha):
    return f"{fecha.day} {MESES_CORTOS[fecha.month - 1]}"


def _texto_tasa(cliente):
    porcentaje = format((cliente.tasa_interes * 100).normalize(), "f")
    tipo = "nominal" if cliente.tipo_tasa_interes == "NOMINAL" else "efectiva"
    return f"{porcentaje} % {tipo} anual"


def tarjeta_de_cliente(cliente, hoy):
    obligaciones = _obligaciones_pendientes(cliente)
    vencidas = [o for o in obligaciones if o["fecha"] < hoy]
    futuras = [o for o in obligaciones if o["fecha"] >= hoy]

    monto_mora = CERO
    monto_semana = CERO
    if vencidas:
        clave = "mora"
        dias = (hoy - vencidas[0]["fecha"]).days
        estado = f"En mora · {dias} día{'s' if dias != 1 else ''}"
        monto_mora = sum((o["monto"] for o in vencidas), CERO)
        proximo = f"Vencido {_fecha_corta(vencidas[0]['fecha'])} · {soles(monto_mora)}"
    elif futuras:
        primera = futuras[0]
        monto_primero = sum((o["monto"] for o in futuras if o["fecha"] == primera["fecha"]), CERO)
        proximo = f"{_fecha_corta(primera['fecha'])} · {soles(monto_primero)}"
        if (primera["fecha"] - hoy).days <= DIAS_VENCE_PRONTO:
            clave, estado = "pronto", "Vence pronto"
            monto_semana = monto_primero
        else:
            clave, estado = "ok", "Al día"
    else:
        clave, estado = "libre", "Sin deuda"
        proximo = "Sin pagos pendientes"

    usado = cliente.saldo_utilizado
    pct = 0
    if cliente.limite_credito > 0:
        pct = max(0, min(int(usado / cliente.limite_credito * 100), 100))

    return {
        "cliente": cliente,
        "clave": clave,
        "estado": estado,
        "iniciales": ((cliente.nombres[:1] + cliente.apellidos[:1]).upper() or "?"),
        "usado": soles(usado),
        "usado_valor": usado,
        "limite": soles(cliente.limite_credito),
        "pct": pct,
        "proximo": proximo,
        "tasa": _texto_tasa(cliente),
        "buscar": f"{cliente.nombres} {cliente.apellidos} {cliente.documento or ''} {cliente.telefono or ''}".lower(),
        "monto_mora": monto_mora,
        "monto_semana": monto_semana,
        **ESTILOS[clave],
    }


def resumen_de_tarjetas(tarjetas):
    por_estado = {k: 0 for k in ESTILOS}
    for t in tarjetas:
        por_estado[t["clave"]] += 1
    return {
        "activos": len(tarjetas),
        "por_cobrar": soles(sum((t["usado_valor"] for t in tarjetas), CERO)),
        "semana": soles(sum((t["monto_semana"] for t in tarjetas), CERO)),
        "semana_n": por_estado["pronto"],
        "mora": soles(sum((t["monto_mora"] for t in tarjetas), CERO)),
        "mora_n": por_estado["mora"],
        "por_estado": por_estado,
    }
