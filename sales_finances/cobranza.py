"""
Estados de cuenta de la tienda (vista de cobranza).

Cumple el punto 6 del enunciado: el listado de lo que debe pagar cada cliente en su
fecha de pago, con el interés compensatorio y el interés por mora por separado.
Usa las mismas reglas que el panel del cliente (panel_cliente.py), así el dueño de la
tienda y el cliente ven exactamente los mismos montos.
"""
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone

from .models import Cliente
from .panel_cliente import (
    MESES_LARGOS,
    _etiqueta_fecha,
    _mora_pendiente,
    _obligaciones_pendientes,
    obligaciones_del_ciclo,
)
from .permissions import staff_requerido
from .services import generar_corte
from .utils_finance import redondear_monto

CERO = Decimal("0.00")
FILTROS = [
    ("todos", "Todos"),
    ("por_pagar", "Por pagar"),
    ("mora", "En mora"),
    ("sin_deuda", "Sin deuda"),
]


def _fecha_larga(fecha):
    return f"{fecha.day} de {MESES_LARGOS[fecha.month - 1].lower()}"


def _resumen_cliente(cliente, hoy):
    """Lo que el cliente debe pagar en su próxima fecha de pago (solo el ciclo, no el saldo futuro)."""
    obligaciones = _obligaciones_pendientes(cliente)
    mora = _mora_pendiente(cliente)

    # Regla única (panel_cliente.obligaciones_del_ciclo): lo atrasado o lo que vence en la próxima fecha.
    del_ciclo, vencidas, futuras, fecha_pago = obligaciones_del_ciclo(cliente, hoy, obligaciones)

    capital = redondear_monto(sum((o["capital"] for o in del_ciclo), CERO))
    interes = redondear_monto(sum((o["interes"] for o in del_ciclo), CERO))
    total = redondear_monto(capital + interes + mora)
    deuda_total = redondear_monto(sum((o["monto"] for o in obligaciones), CERO) + mora)

    if vencidas or mora > 0:
        estado = "mora"
        dias_atraso = (hoy - vencidas[0]["fecha"]).days if vencidas else 0
    elif obligaciones:
        estado = "por_pagar"
        dias_atraso = 0
    else:
        estado = "sin_deuda"
        dias_atraso = 0

    return {
        "cliente": cliente,
        "estado": estado,
        "dias_atraso": dias_atraso,
        "fecha_pago": fecha_pago,
        "fecha_pago_texto": _etiqueta_fecha(fecha_pago) if fecha_pago else "—",
        "dias_para_pago": (fecha_pago - hoy).days if fecha_pago and fecha_pago >= hoy else None,
        "capital": capital,
        "interes": interes,
        "mora": mora,
        "total": total,
        "deuda_total": deuda_total,
    }


@login_required
@staff_requerido
def lista_estados_cuenta(request):
    tienda = request.user.tienda
    if tienda is None:
        # El administrador del sistema no pertenece a ninguna tienda.
        return render(request, "sales_finances/estado_cuenta_list.html", {"sin_tienda": True})

    hoy = timezone.localdate()

    if request.method == "POST" and request.POST.get("accion") == "generar_corte":
        resultado = generar_corte(tienda=tienda, fecha_corte=hoy)
        messages.success(
            request,
            f"Corte generado al {_fecha_larga(hoy)}: "
            f"{resultado.get('estados_cuenta_generados', 0)} estado(s) de cuenta, "
            f"{resultado.get('moras_creadas', 0)} mora(s) nueva(s) y "
            f"{resultado.get('moras_actualizadas', 0)} actualizada(s).",
        )
        return redirect("estado_cuenta_list")

    clientes = Cliente.objects.filter(tienda=tienda, activo=True).order_by("apellidos", "nombres")
    filas = [_resumen_cliente(c, hoy) for c in clientes]

    # Orden: primero los atrasados (más días de atraso primero), luego por fecha de pago, al final sin deuda.
    orden_estado = {"mora": 0, "por_pagar": 1, "sin_deuda": 2}
    filas.sort(key=lambda f: (
        orden_estado[f["estado"]],
        -f["dias_atraso"],
        f["fecha_pago"] or hoy,
        f["cliente"].apellidos,
    ))

    conteo = {clave: 0 for clave, _ in FILTROS}
    conteo["todos"] = len(filas)
    for f in filas:
        conteo[f["estado"]] += 1

    con_deuda = [f for f in filas if f["estado"] != "sin_deuda"]
    en_mora = [f for f in filas if f["estado"] == "mora"]
    proximas = [f["fecha_pago"] for f in filas if f["estado"] == "por_pagar" and f["fecha_pago"]]
    proximo_vencimiento = min(proximas) if proximas else None

    filtro = request.GET.get("estado", "todos")
    if filtro not in conteo:
        filtro = "todos"
    visibles = filas if filtro == "todos" else [f for f in filas if f["estado"] == filtro]

    return render(request, "sales_finances/estado_cuenta_list.html", {
        "hoy_texto": _fecha_larga(hoy),
        "tienda": tienda,
        "filas": visibles,
        "filtro": filtro,
        "filtros": [{"clave": c, "texto": t, "cantidad": conteo[c]} for c, t in FILTROS],
        "por_cobrar": redondear_monto(sum((f["total"] for f in con_deuda), CERO)),
        "clientes_con_deuda": len(con_deuda),
        "clientes_en_mora": len(en_mora),
        "mora_total": redondear_monto(sum((f["mora"] for f in en_mora), CERO)),
        "proximo_vencimiento": _fecha_larga(proximo_vencimiento) if proximo_vencimiento else None,
        "dias_proximo": (proximo_vencimiento - hoy).days if proximo_vencimiento else None,
    })
