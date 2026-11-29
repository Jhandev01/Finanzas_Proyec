"""
Registrar pago (cobranza en caja).

- registrar_pago:  pantalla para cobrar a un cliente.
- resumen_pago:    lo que el cliente debe pagar AHORA, desglosado (JSON).
- confirmar_pago:  registra el cobro (JSON).

Reglas del enunciado:
  * No se aceptan pagos parciales: el cliente paga todo lo exigible del ciclo.
    El ciclo se calcula con la MISMA regla que "Estado de cuenta" y "Mi cuenta"
    (panel_cliente.obligaciones_del_ciclo): lo atrasado o lo que vence en la
    próxima fecha de pago, nunca las cuotas de meses futuros.
  * Prelación (Anexo A): 1.° mora, 2.° interés compensatorio, 3.° capital.
    Cada sol queda registrado en PagoAplicacion con la mora, cuota o compra a la
    que se aplicó.
  * Si el cliente entrega más dinero del exigible, el exceso es su vuelto.
"""
import json
import re
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.html import escape

from .models import Cliente, CronogramaCuota, Mora, Pago, PagoAplicacion, Venta
from .panel_cliente import (
    MESES_LARGOS,
    _etiqueta_fecha,
    _obligaciones_pendientes,
    obligaciones_del_ciclo,
)
from .permissions import staff_requerido
from .services import actualizar_moras, cerrar_listados, sincronizar_cliente
from .utils_finance import redondear_monto

CERO = Decimal("0.00")
METODOS = [
    ("EFECTIVO", "Efectivo"), ("YAPE", "Yape"), ("PLIN", "Plin"),
    ("TRANSFERENCIA", "Transferencia"), ("TARJETA", "Tarjeta"), ("OTRO", "Otro"),
]
METODOS_VALIDOS = {clave for clave, _ in METODOS}
METODOS_CON_OPERACION = {"YAPE", "PLIN", "TRANSFERENCIA"}
MONTO_MAXIMO_PAGO = Decimal("1000000")


def _fecha_larga(fecha):
    return f"{fecha.day} de {MESES_LARGOS[fecha.month - 1].lower()}"


def _iniciales(cliente):
    return "".join(p[:1] for p in (cliente.nombres, cliente.apellidos) if p).upper() or "?"


def _deuda_actual(cliente, hoy):
    """Todo lo necesario para cobrar: obligaciones del ciclo, moras y totales."""
    obligaciones = _obligaciones_pendientes(cliente)
    del_ciclo, vencidas, futuras, fecha = obligaciones_del_ciclo(cliente, hoy, obligaciones)
    moras = [
        m for m in Mora.objects.filter(cliente=cliente).exclude(estado="PAGADA").select_related("cuota", "venta")
        if m.interes_moratorio_calculado - m.interes_moratorio_pagado > 0
    ]
    mora = redondear_monto(sum((m.interes_moratorio_calculado - m.interes_moratorio_pagado for m in moras), CERO))
    interes = redondear_monto(sum((o["interes"] for o in del_ciclo), CERO))
    capital = redondear_monto(sum((o["capital"] for o in del_ciclo), CERO))
    ids_ciclo = {id(o) for o in del_ciclo}
    siguientes = [o for o in futuras if id(o) not in ids_ciclo]
    return {
        "del_ciclo": del_ciclo,
        "moras": moras,
        "mora": mora,
        "interes": interes,
        "capital": capital,
        "exigible": redondear_monto(mora + interes + capital),
        "deuda_total": redondear_monto(sum((o["monto"] for o in obligaciones), CERO) + mora),
        "fecha": fecha,
        "hay_atraso": bool(vencidas),
        "siguiente": siguientes[0] if siguientes else None,
    }


def _cliente_de_la_tienda(request, cliente_id):
    try:
        return Cliente.objects.filter(pk=int(cliente_id), tienda=request.user.tienda, activo=True).first()
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Vistas
# ---------------------------------------------------------------------------

@login_required
@staff_requerido
def registrar_pago(request):
    if request.method == "POST":
        return _pago_desde_formulario_antiguo(request)

    tienda = request.user.tienda
    if tienda is None:
        return render(request, "sales_finances/registrar_pago_pos.html", {"sin_tienda": True})

    clientes = [
        {"id": c.id, "nombre": f"{c.nombres} {c.apellidos}".strip(), "documento": c.documento or "",
         "iniciales": _iniciales(c)}
        for c in Cliente.objects.filter(tienda=tienda, activo=True).order_by("nombres", "apellidos")
    ]
    return render(request, "sales_finances/registrar_pago_pos.html", {
        "pago_datos": {
            "clientes": clientes,
            "clienteInicial": request.GET.get("cliente_id", ""),
            "metodos": [{"clave": c, "texto": t} for c, t in METODOS],
        },
        "hoy_texto": _fecha_larga(timezone.localdate()),
    })


@login_required
@staff_requerido
def resumen_pago(request):
    cliente = _cliente_de_la_tienda(request, request.GET.get("cliente"))
    if cliente is None:
        return JsonResponse({"ok": False, "mensaje": "Selecciona un cliente."})

    hoy = timezone.localdate()
    # Actualiza la mora al día de hoy antes de cobrar (días de atraso reales).
    actualizar_moras(cliente, hoy)
    d = _deuda_actual(cliente, hoy)

    items = []
    for m in d["moras"]:
        origen = f"cuota {m.cuota.num_cuota} de la venta #{m.cuota.venta_id}" if m.cuota_id else f"venta #{m.venta_id}"
        items.append({
            "grupo": "mora", "descripcion": f"Interés por mora · {origen}",
            "detalle": f"{m.dias_mora} día{'s' if m.dias_mora != 1 else ''} de atraso",
            "monto": float(redondear_monto(m.interes_moratorio_calculado - m.interes_moratorio_pagado)),
        })
    for o in d["del_ciclo"]:
        atraso = (hoy - o["fecha"]).days if o["fecha"] < hoy else 0
        items.append({
            "grupo": "obligacion", "descripcion": o["descripcion"],
            "detalle": (f"Venció el {_etiqueta_fecha(o['fecha'])} · {atraso} día{'s' if atraso != 1 else ''} de atraso"
                        if atraso else f"Vence el {_etiqueta_fecha(o['fecha'])}"),
            "vencida": bool(atraso),
            "interes": float(o["interes"]), "capital": float(o["capital"]), "monto": float(o["monto"]),
        })

    siguiente = d["siguiente"]
    return JsonResponse({
        "ok": True,
        "clienteId": cliente.id,
        "exigible": float(d["exigible"]),
        "mora": float(d["mora"]),
        "interes": float(d["interes"]),
        "capital": float(d["capital"]),
        "deudaTotal": float(d["deuda_total"]),
        "hayAtraso": d["hay_atraso"],
        "fecha": _fecha_larga(d["fecha"]) if d["fecha"] else None,
        "items": items,
        "siguiente": ({"fecha": _fecha_larga(siguiente["fecha"]), "monto": float(siguiente["monto"])}
                      if siguiente else None),
        "moneda": cliente.moneda,
    })


@login_required
@staff_requerido
def confirmar_pago(request):
    if request.method != "POST":
        return JsonResponse({"ok": False, "mensaje": "Método no permitido."}, status=405)
    try:
        cuerpo = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "mensaje": "Solicitud no válida."}, status=400)
    if not isinstance(cuerpo, dict):
        return JsonResponse({"ok": False, "mensaje": "Solicitud no válida."}, status=400)
    resultado = _registrar_pago(request, cuerpo.get("cliente"), cuerpo.get("monto"),
                                cuerpo.get("metodo"), cuerpo.get("referencia", ""))
    return JsonResponse(resultado)


# ---------------------------------------------------------------------------
# Registro del pago
# ---------------------------------------------------------------------------

def _registrar_pago(request, cliente_id, monto, metodo, referencia):
    cliente = _cliente_de_la_tienda(request, cliente_id)
    if cliente is None:
        return {"ok": False, "mensaje": "Selecciona un cliente."}
    try:
        bruto = Decimal(str(monto).strip().replace(",", "."))
        if not bruto.is_finite():
            raise InvalidOperation
        recibido = bruto.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError, AttributeError):
        return {"ok": False, "mensaje": "Ingresa un monto válido."}
    if recibido <= 0:
        return {"ok": False, "mensaje": "Ingresa un monto válido."}
    if bruto != recibido:
        return {"ok": False, "mensaje": "El monto debe tener como máximo 2 decimales (ej.: 25.50)."}
    if recibido > MONTO_MAXIMO_PAGO:
        return {"ok": False, "mensaje": "El monto es demasiado grande. Revisa los ceros."}

    metodo = str(metodo or "EFECTIVO").strip().upper()
    if metodo not in METODOS_VALIDOS:
        return {"ok": False, "mensaje": "Elige un método de pago válido."}

    # Yape, Plin y transferencia dejan una constancia: el n.° de operación es obligatorio.
    referencia = str(referencia or "").strip()
    if metodo in METODOS_CON_OPERACION and not referencia:
        return {"ok": False, "mensaje": "Escribe el n.° de operación del pago (lo ves en la constancia)."}
    if referencia and not re.fullmatch(r"[A-Za-z0-9-]{4,30}", referencia):
        return {"ok": False, "mensaje": "El n.° de operación debe tener entre 4 y 30 letras, números o guiones."}

    ahora = timezone.localtime()
    hoy = ahora.date()

    with transaction.atomic():
        # Antes de cobrar se ponen al día la mora y los listados, con los días reales de atraso.
        listados = sincronizar_cliente(cliente, ahora)
        d = _deuda_actual(cliente, hoy)
        exigible = d["exigible"]
        if exigible <= 0:
            return {"ok": False, "mensaje": f"{cliente.nombres} no tiene pagos pendientes."}
        if recibido < exigible:
            falta = redondear_monto(exigible - recibido)
            return {"ok": False, "mensaje": f"No se aceptan pagos parciales: lo exigible es S/ {exigible:.2f} "
                                            f"y faltan S/ {falta:.2f}."}

        vuelto = redondear_monto(recibido - exigible)
        nota = referencia
        if vuelto > 0:
            nota = (f"Entregó S/ {recibido:.2f}, vuelto S/ {vuelto:.2f}. " + referencia).strip()[:100]

        pago = Pago.objects.create(
            tienda=request.user.tienda, cliente=cliente, usuario_registro=request.user,
            monto_pagado=exigible, moneda=cliente.moneda, metodo_pago=metodo, referencia=nota,
        )

        # 1.° Mora
        for m in d["moras"]:
            pendiente = redondear_monto(m.interes_moratorio_calculado - m.interes_moratorio_pagado)
            PagoAplicacion.objects.create(pago=pago, orden_prelacion=1, tipo_aplicacion="MORA",
                                          monto_aplicado=pendiente, mora=m, cuota=m.cuota, venta=m.venta)
            m.interes_moratorio_pagado = m.interes_moratorio_calculado
            m.estado = "PAGADA"
            m.save(update_fields=["interes_moratorio_pagado", "estado"])

        # 2.° Interés compensatorio y 3.° capital, de cada obligación del ciclo
        ventas_tocadas = set()
        for o in d["del_ciclo"]:
            cuota = o["objeto"] if o["tipo"] == "cuota" else None
            venta = o["objeto"] if o["tipo"] == "compra" else cuota.venta
            if o["interes"] > 0:
                PagoAplicacion.objects.create(pago=pago, orden_prelacion=2, tipo_aplicacion="INTERES_COMPENSATORIO",
                                              monto_aplicado=o["interes"], cuota=cuota, venta=venta)
            if o["capital"] > 0:
                PagoAplicacion.objects.create(pago=pago, orden_prelacion=3, tipo_aplicacion="CAPITAL",
                                              monto_aplicado=o["capital"], cuota=cuota, venta=venta)
            if cuota:
                cuota.monto_pagado = cuota.cuota_total
                cuota.estado = "PAGADA"
                cuota.save(update_fields=["monto_pagado", "estado"])
            else:
                venta.estado = "PAGADA"
                venta.save(update_fields=["estado"])
            # Una mora de S/ 0.00 no genera cobro, pero también termina al pagar lo vencido.
            origen = {"cuota": cuota} if cuota else {"venta": venta}
            Mora.objects.filter(cliente=cliente, **origen).exclude(estado="PAGADA").update(estado="PAGADA")
            ventas_tocadas.add(venta.id)

        # Estado de las ventas en cuotas que recibieron pagos
        for venta in Venta.objects.filter(id__in=ventas_tocadas, tipo_pago="CUOTAS"):
            cuotas = CronogramaCuota.objects.filter(venta=venta)
            if not cuotas.exclude(estado="PAGADA").exists():
                nuevo = "PAGADA"
            elif cuotas.filter(estado="MORA").exists():
                nuevo = "MORA"
            else:
                nuevo = "PARCIAL"
            if venta.estado != nuevo:
                venta.estado = nuevo
                venta.save(update_fields=["estado"])

        cerrar_listados(cliente, listados, ahora)

    return {
        "ok": True,
        "pagoId": pago.id,
        "clienteId": cliente.id,
        "cliente": f"{cliente.nombres} {cliente.apellidos}".strip(),
        "metodo": dict(METODOS)[metodo],
        "recibido": float(recibido),
        "aplicado": float(exigible),
        "vuelto": float(vuelto),
        "reparto": {"mora": float(d["mora"]), "interes": float(d["interes"]), "capital": float(d["capital"])},
        "fecha": _fecha_larga(hoy),
    }


def _pago_desde_formulario_antiguo(request):
    """Compatibilidad: POST de formulario (cliente_id, monto_pagado, metodo_pago)."""
    r = _registrar_pago(request, request.POST.get("cliente_id"), request.POST.get("monto_pagado"),
                        request.POST.get("metodo_pago"), request.POST.get("referencia", ""))
    if not r["ok"]:
        return HttpResponse(f'<div class="alert alert-danger">{escape(r["mensaje"])}</div>', status=400)
    return HttpResponse(f'<div class="alert alert-success">Pago de S/ {r["aplicado"]:.2f} registrado correctamente.</div>')
