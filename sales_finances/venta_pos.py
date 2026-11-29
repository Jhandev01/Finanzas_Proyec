"""
Registrar venta al crédito: pantalla tipo "punto de venta".

- registrar_venta: muestra el catálogo con fotos y el ticket (cliente, productos, cuotas).
- cotizar_venta:   calcula en vivo la cuota o el pago único (JSON), sin guardar nada.
- confirmar_venta: registra la venta (JSON).

Seguridad: el navegador solo envía el cliente, los productos con su cantidad y el número
de cuotas. Los precios y el total se toman SIEMPRE de la base de datos (nunca del
navegador), y se validan las reglas de cada producto y del cliente.

El registro final reutiliza views._procesar_registro_venta, para que la venta, el
detalle y el cronograma se guarden exactamente igual que antes.
"""
import json
import re
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse, QueryDict
from django.shortcuts import render
from django.utils.html import escape
from django.utils import timezone

from catalog.models import Producto

from .models import Cliente, Venta
from .panel_cliente import (
    MESES_LARGOS,
    _etiqueta_fecha,
    _mora_pendiente,
    _obligaciones_pendientes,
    _tasa_legible,
    condiciones_de_venta,
)
from .permissions import staff_requerido
from .services import actualizar_moras
from .utils_finance import (
    calcular_cronograma_frances,
    calcular_interes_compensatorio,
    proxima_fecha_con_dia,
    redondear_monto,
)

CERO = Decimal("0.00")
CANTIDAD_MAXIMA = 999


def _fecha_larga(fecha):
    return f"{fecha.day} de {MESES_LARGOS[fecha.month - 1].lower()}"


def _iniciales(cliente):
    partes = [cliente.nombres[:1], cliente.apellidos[:1]]
    return "".join(p for p in partes if p).upper() or "?"


# ---------------------------------------------------------------------------
# Validación común (cotizar, confirmar y el POST antiguo usan la misma)
# ---------------------------------------------------------------------------

def _preparar_venta(request, cliente_id, items, cuotas):
    """
    Valida la venta y devuelve (datos, None) o (None, mensaje_de_error).
    items: lista de {"id": <producto>, "cantidad": <entero>}.
    """
    tienda = request.user.tienda
    try:
        cliente = Cliente.objects.filter(pk=int(cliente_id), tienda=tienda, activo=True).first()
    except (TypeError, ValueError):
        cliente = None
    if cliente is None:
        return None, "Selecciona un cliente."

    try:
        cuotas = int(cuotas)
    except (TypeError, ValueError):
        return None, "Elige cómo pagará el cliente."
    if cuotas < 1:
        return None, "Elige cómo pagará el cliente."

    if items is not None and not isinstance(items, list):
        return None, "Hay un producto con datos no válidos."
    cantidades = {}
    for item in items or []:
        try:
            producto_id = int(item.get("id") or item.get("productoId"))
            cantidad_decimal = Decimal(str(item.get("cantidad", 1)))
            cantidad = int(cantidad_decimal)
            if cantidad != cantidad_decimal:      # 1.5 unidades no es válido
                return None, "La cantidad de cada producto debe ser un número entero."
        except (TypeError, ValueError, AttributeError, ArithmeticError):
            return None, "Hay un producto con datos no válidos."
        if cantidad < 1 or cantidad > CANTIDAD_MAXIMA:
            return None, f"La cantidad de cada producto debe estar entre 1 y {CANTIDAD_MAXIMA}."
        cantidades[producto_id] = cantidades.get(producto_id, 0) + cantidad
    if not cantidades:
        return None, "Agrega al menos un producto."

    productos = {
        p.id: p for p in Producto.objects.filter(tienda=tienda, activo=True, id__in=cantidades.keys())
    }
    if len(productos) != len(cantidades):
        return None, "Uno de los productos ya no está disponible. Recarga la página."

    tipo_pago = "FIN_MES" if cuotas == 1 else "CUOTAS"
    for p in productos.values():
        if p.tipo_venta_permitida == "CONTADO":
            return None, f"«{p.nombre}» solo se vende al contado."
        if tipo_pago == "CUOTAS" and p.tipo_credito_permitido == "FIN_MES":
            return None, f"«{p.nombre}» solo se vende con pago único a fin de mes."
        if tipo_pago == "FIN_MES" and p.tipo_credito_permitido == "CUOTAS":
            return None, f"«{p.nombre}» solo se vende en cuotas."

    if tipo_pago == "CUOTAS" and cuotas > cliente.max_meses_credito:
        return None, f"El crédito de {cliente.nombres} permite hasta {cliente.max_meses_credito} cuotas."

    lineas = [(productos[pid], cant) for pid, cant in cantidades.items()]
    total = redondear_monto(sum((p.precio_credito * c for p, c in lineas), CERO))
    disponible = cliente.credito_disponible
    if total > disponible:
        faltante = redondear_monto(total - disponible)
        return None, f"Supera el crédito disponible de {cliente.nombres} por S/ {faltante:.2f}."

    return {
        "cliente": cliente,
        "tipo_pago": tipo_pago,
        "cuotas": cuotas,
        "lineas": lineas,
        "total": total,
        "disponible": disponible,
    }, None


def _leer_json(request):
    try:
        cuerpo = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return None, "Solicitud no válida."
    if not isinstance(cuerpo, dict):
        return None, "Solicitud no válida."
    return cuerpo, None


# ---------------------------------------------------------------------------
# Vistas
# ---------------------------------------------------------------------------

@login_required
@staff_requerido
def registrar_venta(request):
    if request.method == "POST":
        return _registrar_desde_formulario_antiguo(request)

    tienda = request.user.tienda
    if tienda is None:
        return render(request, "sales_finances/registrar_venta_pos.html", {"sin_tienda": True})

    hoy = timezone.localdate()
    clientes = []
    for c in Cliente.objects.filter(tienda=tienda, activo=True).order_by("nombres", "apellidos"):
        actualizar_moras(c, hoy)
        obligaciones = _obligaciones_pendientes(c)
        vencidas = [o for o in obligaciones if o["fecha"] < hoy]
        mora = _mora_pendiente(c)
        clientes.append({
            "id": c.id,
            "nombre": f"{c.nombres} {c.apellidos}".strip(),
            "documento": c.documento or "",
            "iniciales": _iniciales(c),
            "disponible": float(c.credito_disponible),
            "limite": float(c.limite_credito),
            "maxCuotas": int(c.max_meses_credito),
            "diaCorte": c.dia_corte,
            "diaPago": c.dia_pago,
            "tasa": _tasa_legible(c),
            "enMora": bool(vencidas) or mora > 0,
            "diasAtraso": (hoy - vencidas[0]["fecha"]).days if vencidas else 0,
        })

    productos = [
        {
            "id": p.id,
            "nombre": p.nombre,
            "marca": p.marca or "",
            "precio": float(p.precio_credito),
            "imagen": p.url_imagen or "",
            "tipoVenta": p.tipo_venta_permitida,
            "tipoCredito": p.tipo_credito_permitido,
        }
        for p in Producto.objects.filter(tienda=tienda, activo=True).order_by("nombre")
    ]

    return render(request, "sales_finances/registrar_venta_pos.html", {
        "venta_datos": {
            "clientes": clientes,
            "productos": productos,
            "clienteInicial": request.GET.get("cliente_id", ""),
        },
        "hoy_texto": _fecha_larga(hoy),
    })


@login_required
@staff_requerido
def cotizar_venta(request):
    """Calcula el pago (sin guardar). Recibe JSON: {cliente, items:[{id,cantidad}], cuotas}."""
    if request.method != "POST":
        return JsonResponse({"ok": False, "mensaje": "Método no permitido."}, status=405)
    cuerpo, error = _leer_json(request)
    if error:
        return JsonResponse({"ok": False, "mensaje": error}, status=400)

    datos, error = _preparar_venta(request, cuerpo.get("cliente"), cuerpo.get("items"), cuerpo.get("cuotas"))
    if error:
        return JsonResponse({"ok": False, "mensaje": error})

    cliente, total, cuotas = datos["cliente"], datos["total"], datos["cuotas"]
    ahora = timezone.localtime()
    hoy = ahora.date()
    tasa, tipo_tasa = cliente.tasa_interes, cliente.tipo_tasa_interes

    if datos["tipo_pago"] == "FIN_MES":
        fecha_corte, dias_gracia, vencimiento = condiciones_de_venta(cliente, ahora, "FIN_MES")
        interes = calcular_interes_compensatorio(
            total, tasa, tipo_tasa, max((vencimiento - hoy).days, 0), cliente.capitalizacion
        )
        pagos = [{
            "numero": 1, "fecha": _etiqueta_fecha(vencimiento),
            "interes": float(interes), "amortizacion": float(total),
            "cuota": float(redondear_monto(total + interes)),
        }]
        interes_total = interes
        capital_financiado = total
    else:
        fecha_corte, dias_gracia, vencimiento = condiciones_de_venta(cliente, ahora, "CUOTAS")
        resultado = calcular_cronograma_frances(
            monto_capital=total, tasa=tasa, tipo_tasa=tipo_tasa,
            num_cuotas=cuotas, dias_gracia=dias_gracia, capitalizacion=cliente.capitalizacion,
        )
        pagos = []
        fecha = vencimiento
        for c in resultado["cuotas"]:
            pagos.append({
                "numero": c["num_cuota"], "fecha": _etiqueta_fecha(fecha),
                "interes": float(c["cuota_interes"]), "amortizacion": float(c["cuota_capital"]),
                "cuota": float(c["cuota_total"]),
            })
            fecha = _siguiente_pago(fecha, cliente)
        interes_total = sum((c["cuota_total"] for c in resultado["cuotas"]), CERO) - total
        capital_financiado = resultado["capital_capitalizado"]

    return JsonResponse({
        "ok": True,
        "tipoPago": datos["tipo_pago"],
        "cuotas": cuotas,
        "total": float(total),
        "capitalFinanciado": float(capital_financiado),
        "diasGracia": dias_gracia,
        "fechaCorte": _fecha_larga(fecha_corte),
        "primerPago": _fecha_larga(vencimiento),
        "pagos": pagos,
        "interesTotal": float(redondear_monto(interes_total)),
        "totalAPagar": float(redondear_monto(sum((Decimal(str(p["cuota"])) for p in pagos), CERO))),
        "creditoRestante": float(redondear_monto(datos["disponible"] - total)),
    })


def _siguiente_pago(fecha, cliente):
    """Misma regla que _procesar_registro_venta: el siguiente día de pago después de 'fecha'."""
    return proxima_fecha_con_dia(fecha + timedelta(days=1), cliente.dia_pago)


@login_required
@staff_requerido
def confirmar_venta(request):
    """Registra la venta. Recibe JSON: {cliente, items:[{id,cantidad}], cuotas}."""
    if request.method != "POST":
        return JsonResponse({"ok": False, "mensaje": "Método no permitido."}, status=405)
    cuerpo, error = _leer_json(request)
    if error:
        return JsonResponse({"ok": False, "mensaje": error}, status=400)

    datos, error = _preparar_venta(request, cuerpo.get("cliente"), cuerpo.get("items"), cuerpo.get("cuotas"))
    if error:
        return JsonResponse({"ok": False, "mensaje": error})

    respuesta = _registrar(request, datos)
    if respuesta.status_code != 200:
        texto = re.sub(r"<[^>]+>", "", respuesta.content.decode()).strip()
        return JsonResponse({"ok": False, "mensaje": texto or "No se pudo registrar la venta."})

    venta = (Venta.objects.filter(cliente=datos["cliente"], usuario_registro=request.user)
             .order_by("-id").first())
    return JsonResponse({
        "ok": True,
        "mensaje": f"Venta registrada a {datos['cliente'].nombres} por S/ {datos['total']:.2f}.",
        "ventaId": venta.id if venta else None,
        "clienteId": datos["cliente"].id,
    })


def _registrar(request, datos):
    """Arma un POST con datos confiables (precios de la BD) y usa el registro existente."""
    from . import views

    confiable = QueryDict(mutable=True)
    confiable.update({
        "cliente_id": str(datos["cliente"].id),
        "tipo_pago": datos["tipo_pago"],
        "num_cuotas": str(datos["cuotas"]),
        "monto_total": str(datos["total"]),
        "items_json": json.dumps([
            {"productoId": p.id, "cantidad": c, "precio": str(p.precio_credito)} for p, c in datos["lineas"]
        ]),
    })
    request.POST = confiable
    return views._procesar_registro_venta(request)


def _registrar_desde_formulario_antiguo(request):
    """Compatibilidad: POST de formulario con items_json (productoId, cantidad)."""
    try:
        items = json.loads(request.POST.get("items_json", "[]"))
    except ValueError:
        items = []
    tipo_pago = request.POST.get("tipo_pago")
    cuotas = 1 if tipo_pago == "FIN_MES" else request.POST.get("num_cuotas", 1)
    datos, error = _preparar_venta(request, request.POST.get("cliente_id"), items, cuotas)
    if error:
        return HttpResponse(f'<div class="alert alert-danger">{escape(error)}</div>', status=400)
    return _registrar(request, datos)
