"""
sales_finances/views.py
Vistas de pantalla completa (registrar_venta, estado_cuenta, registrar_pago,
dashboard_cliente) + endpoints htmx que devuelven fragmentos HTML parciales
(previsualizar_cuota, consultar_credito_disponible, previsualizar_imputacion).

Nota: por ser un proyecto academico, la agregacion de "deuda pendiente" de un
cliente se simplifica sumando directamente sobre CronogramaCuota y Mora en
Python. En un sistema en produccion conviene resolverlo con anotaciones
(Sum/annotate) para no traer todo a memoria.
"""
import json
import secrets
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Sum
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import CreateView, ListView, UpdateView, DeleteView

from catalog.models import Producto
from .models import (
    Cliente, Venta, VentaDetalle, CronogramaCuota, Mora,
    EstadoCuenta, Pago, PagoAplicacion,
)
from .forms import ClienteForm, ClienteUpdateForm
from core.models import Usuario
from .panel_cliente import condiciones_de_venta
from .permissions import AdminTiendaRequeridoMixin, staff_requerido, StaffRequeridoMixin
from .services import generar_corte, sincronizar_cliente
from .utils_finance import (
    calcular_cronograma_frances,
    calcular_interes_compensatorio,
    imputar_pago,
    redondear_monto,
    proxima_fecha_con_dia,  # <-- Importada desde utils_finance
)


# ---------------------------------------------------------------------------
# Helpers internos
# ---------------------------------------------------------------------------

def _id_valido(valor):
    """Devuelve el id como entero, o None si viene vacío o con basura (evita errores 500)."""
    try:
        numero = int(str(valor).strip())
    except (TypeError, ValueError):
        return None
    return numero if numero > 0 else None


def _decimal_valido(valor, maximo=Decimal("99999999.99")):
    """Decimal finito entre 0 y 'maximo', o None si no es un número válido."""
    try:
        numero = Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, ValueError, TypeError, AttributeError):
        return None
    if not numero.is_finite() or numero < 0 or numero > maximo:
        return None
    return numero


def _deuda_pendiente_cliente(cliente):
    """Suma la mora, el interes compensatorio y el capital pendientes de un
    cliente a traves de sus cuotas y registros de mora activos."""
    moras = Mora.objects.filter(cliente=cliente).exclude(estado="PAGADA")
    mora_pendiente = sum(
        (m.interes_moratorio_calculado - m.interes_moratorio_pagado for m in moras),
        Decimal("0.00"),
    )

    cuotas = CronogramaCuota.objects.filter(venta__cliente=cliente).exclude(estado="PAGADA")
    interes_pendiente = Decimal("0.00")
    capital_pendiente = Decimal("0.00")
    for c in cuotas:
        saldo_cuota = redondear_monto(c.cuota_total - c.monto_pagado)
        # aproximacion simple: primero se cubre el interes de la cuota, luego el capital
        interes_no_cubierto = min(saldo_cuota, c.cuota_interes)
        interes_pendiente += interes_no_cubierto
        capital_pendiente += redondear_monto(saldo_cuota - interes_no_cubierto)

    # ventas a fin de mes que aun no se pagan (capital puro, sin cuotas)
    ventas_fin_mes = Venta.objects.filter(
        cliente=cliente, tipo_pago="FIN_MES"
    ).exclude(estado__in=["PAGADA", "ANULADA"])
    for v in ventas_fin_mes:
        capital_pendiente += v.monto_total

    return {
        "mora": redondear_monto(mora_pendiente),
        "interes": redondear_monto(interes_pendiente),
        "capital": redondear_monto(capital_pendiente),
    }


def _actualizar_estado_mora(cliente, monto_aplicado_mora):
    """Aplica el monto a las moras pendientes del cliente en orden antigüedad."""
    if monto_aplicado_mora <= 0:
        return
    moras = Mora.objects.filter(cliente=cliente).exclude(estado="PAGADA").order_by('fecha_inicio_mora')
    remaining = monto_aplicado_mora
    for mora in moras:
        if remaining <= 0:
            break
        pendiente = mora.interes_moratorio_calculado - mora.interes_moratorio_pagado
        aplicar = min(remaining, pendiente)
        mora.interes_moratorio_pagado = redondear_monto(mora.interes_moratorio_pagado + aplicar)
        # guardar
        mora.save(update_fields=['interes_moratorio_pagado'])
        # actualizar estado
        if mora.interes_moratorio_pagado >= mora.interes_moratorio_calculado:
            mora.estado = "PAGADA"
        elif mora.interes_moratorio_pagado > 0:
            mora.estado = "PARCIAL"
        else:
            mora.estado = "PENDIENTE"
        mora.save(update_fields=['estado'])
        remaining -= aplicar


def _actualizar_estado_cuotas(cliente, monto_aplicado_interes, monto_aplicado_capital):
    """Aplica los montos a las cuotas pendientes del cliente en orden antigüedad."""
    total_aplicado = monto_aplicado_interes + monto_aplicado_capital
    if total_aplicado <= 0:
        return
    cuotas = CronogramaCuota.objects.filter(venta__cliente=cliente).exclude(estado="PAGADA").order_by('venta__fecha_hora', 'num_cuota')
    remaining = total_aplicado
    for cuota in cuotas:
        if remaining <= 0:
            break
        pendiente = cuota.cuota_total - cuota.monto_pagado
        aplicar = min(remaining, pendiente)
        cuota.monto_pagado = redondear_monto(cuota.monto_pagado + aplicar)
        cuota.save(update_fields=['monto_pagado'])
        # actualizar estado
        if cuota.monto_pagado >= cuota.cuota_total:
            cuota.estado = "PAGADA"
        elif cuota.monto_pagado > 0:
            cuota.estado = "PARCIAL"
        else:
            cuota.estado = "PENDIENTE"
        cuota.save(update_fields=['estado'])
        remaining -= aplicar


def _actualizar_estado_ventas(cliente):
    """Recalcula el estado de cada venta del cliente basado en cuotas y moras."""
    ventas = Venta.objects.filter(cliente=cliente)
    for venta in ventas:
        # determinar si hay moras pendientes
        moras_pendientes = Mora.objects.filter(cliente=cliente).exclude(estado="PAGADA").exists()
        # determinar si hay cuotas pendientes
        cuotas_pendientes = CronogramaCuota.objects.filter(venta=venta).exclude(estado="PAGADA").exists()
        if moras_pendientes:
            nuevo_estado = "MORA"
        elif cuotas_pendientes:
            nuevo_estado = "PARCIAL"
        else:
            nuevo_estado = "PAGADA"
        if venta.estado != nuevo_estado:
            venta.estado = nuevo_estado
            venta.save(update_fields=['estado'])


# ---------------------------------------------------------------------------
# REGISTRAR VENTA
# ---------------------------------------------------------------------------

@login_required
@staff_requerido
def registrar_venta(request):
    if request.method == "POST":
        return _procesar_registro_venta(request)

    clientes = Cliente.objects.filter(tienda=request.user.tienda, activo=True)
    productos = Producto.objects.filter(tienda=request.user.tienda, activo=True)
    productos_data = [
        {"id": p.id, "nombre": p.nombre, "precio_credito": float(p.precio_credito)}
        for p in productos
    ]
    return render(request, "sales_finances/registrar_venta.html", {
        "clientes": clientes,
        "productos_data": productos_data,
    })


def _procesar_registro_venta(request):
    cliente = get_object_or_404(Cliente, pk=request.POST.get("cliente_id"), tienda=request.user.tienda)
    tipo_pago = request.POST.get("tipo_pago")
    num_cuotas = int(request.POST.get("num_cuotas", 1))
    monto_total = Decimal(request.POST.get("monto_total", "0"))
    items = json.loads(request.POST.get("items_json", "[]"))

    # --- Validaciones de negocio ---
    if monto_total <= 0 or not items:
        return HttpResponse(
            '<div class="alert alert-danger">Agrega al menos un producto.</div>', status=400
        )
    if monto_total > cliente.credito_disponible:
        return HttpResponse(
            '<div class="alert alert-danger">La venta excede la linea de credito disponible.</div>',
            status=400,
        )
    if tipo_pago == "CUOTAS" and num_cuotas > cliente.max_meses_credito:
        return HttpResponse(
            f'<div class="alert alert-danger">Maximo {cliente.max_meses_credito} cuotas permitidas.</div>',
            status=400,
        )

    # Misma regla que el simulador del cliente: usa la fecha y la hora de la compra.
    fecha_corte_aplicable, dias_gracia, fecha_primer_vencimiento = condiciones_de_venta(
        cliente, timezone.localtime(), tipo_pago)

    # Determine amount to finance (considering grace period interest for cuotas)
    if tipo_pago == "CUOTAS":
        resultado = calcular_cronograma_frances(
            monto_capital=monto_total,
            tasa=cliente.tasa_interes,
            tipo_tasa=cliente.tipo_tasa_interes,
            num_cuotas=num_cuotas,
            dias_gracia=dias_gracia,
            capitalizacion=cliente.capitalizacion,
        )
        monto_financiado = resultado["capital_capitalizado"]
    else:
        monto_financiado = monto_total
        resultado = None

    with transaction.atomic():
        venta = Venta.objects.create(
            tienda=request.user.tienda,
            cliente=cliente,
            usuario_registro=request.user,
            tipo_pago=tipo_pago,
            num_cuotas=num_cuotas if tipo_pago == "CUOTAS" else 1,
            moneda=cliente.moneda,
            monto_total=monto_financiado,
            fecha_corte_aplicable=fecha_corte_aplicable,
            fecha_primer_vencimiento=fecha_primer_vencimiento,
            dias_gracia_primer_periodo=dias_gracia,
            # Se congelan las condiciones pactadas: un cambio posterior en el cliente no altera esta venta.
            tasa_interes_pactada=cliente.tasa_interes,
            tipo_tasa_interes_pactada=cliente.tipo_tasa_interes,
            tasa_moratoria_pactada=cliente.tasa_moratoria,
            tipo_tasa_moratoria_pactada=cliente.tipo_tasa_moratoria,
            capitalizacion_pactada=cliente.capitalizacion,
        )
        for item in items:
            producto = get_object_or_404(Producto, pk=item["productoId"], tienda=request.user.tienda)
            cantidad = Decimal(str(item["cantidad"]))
            precio = Decimal(str(item["precio"]))
            VentaDetalle.objects.create(
                venta=venta, producto=producto, cantidad=cantidad,
                precio_unitario=precio, subtotal=redondear_monto(cantidad * precio),
            )

        if tipo_pago == "CUOTAS":
            fecha_venc = fecha_primer_vencimiento
            for cuota in resultado["cuotas"]:
                CronogramaCuota.objects.create(
                    venta=venta,
                    num_cuota=cuota["num_cuota"],
                    fecha_vencimiento=fecha_venc,
                    dias_periodo=cuota["dias_periodo"],
                    saldo_capital_inicial=cuota["saldo_capital_inicial"],
                    cuota_capital=cuota["cuota_capital"],
                    cuota_interes=cuota["cuota_interes"],
                    cuota_total=cuota["cuota_total"],
                    saldo_capital_final=cuota["saldo_capital_final"],
                )
                # Move to next payment date: find the next dia_pago after current fecha_venc
                fecha_venc = proxima_fecha_con_dia(fecha_venc + timedelta(days=1), cliente.dia_pago)

    response = HttpResponse(
        '<div class="alert alert-success"><i class="bi bi-check-circle"></i> Venta registrada correctamente.</div>'
    )
    response["HX-Trigger"] = json.dumps({"show-toast": {"mensaje": "Venta registrada", "tipo": "success"}})
    return response


# ---------------------------------------------------------------------------
# ENDPOINT HTMX: preview de cuota / interes compensatorio
# ---------------------------------------------------------------------------

@login_required
@staff_requerido
def previsualizar_cuota(request):
    cliente_id = _id_valido(request.GET.get("cliente_id"))
    monto_total = _decimal_valido(request.GET.get("monto_total") or "0")
    tipo_pago = request.GET.get("tipo_pago", "FIN_MES")
    if tipo_pago not in ("FIN_MES", "CUOTAS"):
        tipo_pago = "FIN_MES"
    try:
        num_cuotas = int(request.GET.get("num_cuotas", 1))
    except (TypeError, ValueError):
        num_cuotas = 0

    contexto = {"tipo_pago": tipo_pago}

    if cliente_id is None or monto_total is None or monto_total <= 0 or not 1 <= num_cuotas <= 36:
        return HttpResponse(
            '<div class="alert alert-secondary small mb-0">Completa cliente y productos primero.</div>'
        )

    cliente = get_object_or_404(Cliente, pk=cliente_id, tienda=request.user.tienda)

    contexto["credito_disponible"] = cliente.credito_disponible
    contexto["excede_limite"] = monto_total > cliente.credito_disponible
    contexto["max_meses_credito"] = cliente.max_meses_credito
    contexto["excede_meses"] = tipo_pago == "CUOTAS" and num_cuotas > cliente.max_meses_credito

    if not contexto["excede_limite"] and not contexto["excede_meses"]:
        ahora = timezone.localtime()
        _, dias_gracia, vencimiento = condiciones_de_venta(cliente, ahora, tipo_pago)
        if tipo_pago == "CUOTAS":
            contexto["resultado"] = calcular_cronograma_frances(
                monto_capital=monto_total,
                tasa=cliente.tasa_interes,
                tipo_tasa=cliente.tipo_tasa_interes,
                num_cuotas=num_cuotas,
                dias_gracia=dias_gracia,
                capitalizacion=cliente.capitalizacion,
            )
        else:
            interes = calcular_interes_compensatorio(
                monto_capital=monto_total,
                tasa=cliente.tasa_interes,
                tipo_tasa=cliente.tipo_tasa_interes,
                dias_transcurridos=(vencimiento - ahora.date()).days,
                capitalizacion=cliente.capitalizacion,
            )
            contexto["interes_compensatorio"] = {
                "interes_compensatorio": interes,
                "monto_total": redondear_monto(monto_total + interes),
            }

    return render(request, "sales_finances/partials/_cuota_preview.html", contexto)


# ---------------------------------------------------------------------------
# ENDPOINT HTMX: credito disponible del cliente seleccionado
# ---------------------------------------------------------------------------

@login_required
@staff_requerido
def consultar_credito_disponible(request):
    cliente_id = _id_valido(request.GET.get("cliente_id"))
    if cliente_id is None:
        return render(request, "sales_finances/partials/_credito_disponible.html", {"cliente": None})

    cliente = get_object_or_404(Cliente, pk=cliente_id, tienda=request.user.tienda)
    porcentaje_usado = 0
    if cliente.limite_credito > 0:
        porcentaje_usado = min(
            int((cliente.saldo_utilizado / cliente.limite_credito) * 100), 100
        )
    return render(request, "sales_finances/partials/_credito_disponible.html", {
        "cliente": cliente,
        "porcentaje_usado": porcentaje_usado,
    })


# ---------------------------------------------------------------------------
# ESTADO DE CUENTA
# ---------------------------------------------------------------------------

@login_required
@staff_requerido
def estado_cuenta(request, cliente_id):
    cliente = get_object_or_404(Cliente, pk=cliente_id, tienda=request.user.tienda)
    ahora = timezone.localtime()
    # Los listados cuyo corte ya pasó se generan solos; los pagados quedan como constancia.
    por_pagar = sincronizar_cliente(cliente, ahora)
    pagados = EstadoCuenta.objects.filter(cliente=cliente, estado="PAGADO")
    historial = sorted({e.pk: e for e in [*por_pagar, *pagados]}.values(),
                       key=lambda e: e.fecha_corte, reverse=True)

    if request.GET.get("listado"):
        elegido = _id_valido(request.GET["listado"])
        ec = next((e for e in historial if e.pk == elegido), None)
        if ec is None:
            raise Http404("Ese listado no es de este cliente.")
    else:
        ec = por_pagar[-1] if por_pagar else next(iter(historial), None)

    proximo_corte, _, proximo_pago = condiciones_de_venta(cliente, ahora, "FIN_MES")
    return render(request, "sales_finances/estado_cuenta.html", {
        "cliente": cliente,
        "estado_cuenta": ec,
        "detalles": ec.detalles_estado_cuenta.order_by("id") if ec else [],
        "historial": historial,
        "proximo_corte": proximo_corte,
        "proximo_pago": proximo_pago,
    })


# ---------------------------------------------------------------------------
# REGISTRAR PAGO (COBRANZA)
# ---------------------------------------------------------------------------

@login_required
@staff_requerido
def registrar_pago(request):
    if request.method == "POST":
        return _procesar_registro_pago(request)

    clientes = Cliente.objects.filter(tienda=request.user.tienda, activo=True)
    return render(request, "sales_finances/registrar_pago.html", {"clientes": clientes})


def _procesar_registro_pago(request):
    cliente = get_object_or_404(Cliente, pk=request.POST.get("cliente_id"), tienda=request.user.tienda)
    monto_pagado = Decimal(request.POST.get("monto_pagado", "0"))
    metodo_pago = request.POST.get("metodo_pago", "EFECTIVO")

    if monto_pagado <= 0:
        return HttpResponse('<div class="alert alert-danger">Ingresa un monto válido.</div>', status=400)

    # Ensure EstadoCuenta is up-to-date (red de seguridad)
    generar_corte(tienda=request.user.tienda)

    deuda = _deuda_pendiente_cliente(cliente)
    # Get the latest EstadoCuenta for this cliente
    estado_cuenta = EstadoCuenta.objects.filter(cliente=cliente).order_by('-fecha_corte').first()
    if estado_cuenta:
        total_pendiente = estado_cuenta.total_a_pagar
    else:
        # No EstadoCuenta generated yet (no deuda pendiente de corte)
        total_pendiente = redondear_monto(deuda["mora"] + deuda["interes"] + deuda["capital"])

    if monto_pagado < total_pendiente:
        return HttpResponse(f'<div class="alert alert-danger">No se permiten pagos parciales. La deuda total pendiente es S/ {total_pendiente:.2f}. Debes pagar el monto completo.</div>', status=400)

    aplicacion = imputar_pago(
        monto_pagado,
        mora_pendiente=deuda["mora"],
        interes_pendiente=deuda["interes"],
        capital_pendiente=deuda["capital"],
    )

    with transaction.atomic():
        pago = Pago.objects.create(
            tienda=request.user.tienda,
            cliente=cliente,
            usuario_registro=request.user,
            monto_pagado=monto_pagado,
            moneda=cliente.moneda,
            metodo_pago=metodo_pago,
        )
        if aplicacion["aplicado_mora"] > 0:
            PagoAplicacion.objects.create(
                pago=pago, orden_prelacion=1, tipo_aplicacion="MORA",
                monto_aplicado=aplicacion["aplicado_mora"],
            )
        if aplicacion["aplicado_interes_compensatorio"] > 0:
            PagoAplicacion.objects.create(
                pago=pago, orden_prelacion=2, tipo_aplicacion="INTERES_COMPENSATORIO",
                monto_aplicado=aplicacion["aplicado_interes_compensatorio"],
            )
        if aplicacion["aplicado_capital"] > 0:
            PagoAplicacion.objects.create(
                pago=pago, orden_prelacion=3, tipo_aplicacion="CAPITAL",
                monto_aplicado=aplicacion["aplicado_capital"],
            )
        # Actualizar estados de mora, cuotas y ventas
        _actualizar_estado_mora(cliente, aplicacion["aplicado_mora"])
        _actualizar_estado_cuotas(cliente, aplicacion["aplicado_interes_compensatorio"], aplicacion["aplicado_capital"])
        _actualizar_estado_ventas(cliente)

    response = HttpResponse(
        f'<div class="alert alert-success"><i class="bi bi-check-circle"></i> '
        f'Pago de S/ {monto_pagado:.2f} registrado correctamente.</div>'
    )
    response["HX-Trigger"] = json.dumps({"show-toast": {"mensaje": "Pago registrado", "tipo": "success"}})
    return response


# ---------------------------------------------------------------------------
# ENDPOINT HTMX: preview de imputacion en vivo
# ---------------------------------------------------------------------------

@login_required
@staff_requerido
def previsualizar_imputacion(request):
    cliente_id = _id_valido(request.GET.get("cliente_id"))
    monto_pagado = _decimal_valido(request.GET.get("monto_pagado") or "0")

    if cliente_id is None or monto_pagado is None:
        return render(request, "sales_finances/partials/_imputacion_preview.html", {"cliente": None})

    cliente = get_object_or_404(Cliente, pk=cliente_id, tienda=request.user.tienda)
    deuda = _deuda_pendiente_cliente(cliente)
    imputacion = imputar_pago(
        monto_pagado,
        mora_pendiente=deuda["mora"],
        interes_pendiente=deuda["interes"],
        capital_pendiente=deuda["capital"],
    )
    return render(request, "sales_finances/partials/_imputacion_preview.html", {
        "cliente": cliente,
        "deuda": deuda,
        "imputacion": imputacion,
    })


# ---------------------------------------------------------------------------
# DASHBOARD DEL CLIENTE
# ---------------------------------------------------------------------------

@login_required
def dashboard_cliente(request):
    cliente = get_object_or_404(Cliente, usuario=request.user)
    deuda = _deuda_pendiente_cliente(cliente)
    deuda_actual = redondear_monto(deuda["mora"] + deuda["interes"] + deuda["capital"])

    hoy = timezone.localdate()
    fecha_pago_pactada = proxima_fecha_con_dia(hoy, cliente.dia_pago)  # <-- Usamos la función importada
    dias_restantes = (fecha_pago_pactada - hoy).days

    porcentaje_usado = 0
    if cliente.limite_credito > 0:
        porcentaje_usado = min(int((cliente.saldo_utilizado / cliente.limite_credito) * 100), 100)

    ultimas_ventas = Venta.objects.filter(cliente=cliente).order_by("-fecha_hora")[:8]

    # Historial de consumo: suma de monto_total por mes, ultimos 6 meses
    historial_labels, historial_valores = _historial_consumo(cliente)

    return render(request, "sales_finances/dashboard_cliente.html", {
        "cliente": cliente,
        "deuda_actual": deuda_actual,
        "fecha_pago_pactada": fecha_pago_pactada,
        "dias_restantes": dias_restantes,
        "porcentaje_usado": porcentaje_usado,
        "ultimas_ventas": ultimas_ventas,
        "historial_labels": json.dumps(historial_labels),
        "historial_valores": json.dumps(historial_valores),
    })


def cliente_credenciales_generadas(request):
    password = request.session.pop('password_generada_cliente', None)
    email = request.session.pop('email_generado_cliente', None)
    if not password:
        return redirect('sales_finances:cliente_list')
    return render(request, 'sales_finances/cliente_credenciales.html', {
        'email': email,
        'password': password,
    })


def _historial_consumo(cliente):
    """Devuelve (labels, valores) de consumo mensual de los ultimos 6 meses."""
    hoy = timezone.localdate()
    meses = []
    for i in range(5, -1, -1):
        mes = (hoy.month - i - 1) % 12 + 1
        anio = hoy.year + ((hoy.month - i - 1) // 12)
        meses.append((anio, mes))

    labels = [f"{m:02d}/{a}" for a, m in meses]
    valores = []
    for anio, mes in meses:
        total = Venta.objects.filter(
            cliente=cliente,
            fecha_hora__year=anio,
            fecha_hora__month=mes
        ).aggregate(s=Sum("monto_total"))["s"] or 0
        valores.append(float(total))

    return labels, valores


# ---------------------------------------------------------------------------
# VISTAS BASADAS EN CLASE PARA CLIENTE (con control de rol)
# ---------------------------------------------------------------------------

class ClienteCreateView(AdminTiendaRequeridoMixin, CreateView):
    model = Cliente
    form_class = ClienteForm
    template_name = "sales_finances/cliente_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["tienda"] = self.request.user.tienda
        return kwargs

    def form_valid(self, form):
        form.instance.tienda = self.request.user.tienda
        email = form.cleaned_data['email']
        password_generada = secrets.token_urlsafe(8)  # contraseña temporal legible
        usuario = Usuario.objects.create_user(
            email=email,
            password=password_generada,
            first_name=form.cleaned_data['nombres'],
            last_name=form.cleaned_data['apellidos'],
            rol='CLIENTE',
            tienda=self.request.user.tienda,
            debe_cambiar_clave=True,      # la contraseña generada es temporal
        )
        form.instance.usuario = usuario
        response = super().form_valid(form)
        # Guarda la contraseña generada en sesión para mostrarla UNA vez en la
        # página de confirmación
        self.request.session['password_generada_cliente'] = password_generada
        self.request.session['email_generado_cliente'] = email
        return response

    def get_success_url(self):
        return reverse_lazy('sales_finances:cliente_credenciales_generadas')


class ClienteListView(StaffRequeridoMixin, ListView):
    model = Cliente
    template_name = "sales_finances/cliente_list.html"
    context_object_name = 'clientes'
    paginate_by = 20

    def get_queryset(self):
        return Cliente.objects.filter(tienda=self.request.user.tienda, activo=True).order_by("nombres", "apellidos")

    def get_context_data(self, **kwargs):
        from .tarjetas_clientes import resumen_de_tarjetas, tarjeta_de_cliente

        contexto = super().get_context_data(**kwargs)
        hoy = timezone.localdate()
        # El resumen de arriba cuenta a todos los clientes; las tarjetas, solo los de esta página.
        todos = [tarjeta_de_cliente(c, hoy) for c in self.get_queryset()]
        contexto["resumen"] = resumen_de_tarjetas(todos)
        ids_pagina = {c.pk for c in contexto["clientes"]}
        contexto["tarjetas"] = [t for t in todos if t["cliente"].pk in ids_pagina]
        return contexto


class ClienteUpdateView(AdminTiendaRequeridoMixin, UpdateView):
    model = Cliente
    form_class = ClienteUpdateForm
    template_name = "sales_finances/cliente_form.html"
    success_url = reverse_lazy("sales_finances:cliente_list")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["tienda"] = self.request.user.tienda
        return kwargs

    def get_queryset(self):
        return Cliente.objects.filter(tienda=self.request.user.tienda)


class ClienteDeleteView(AdminTiendaRequeridoMixin, DeleteView):
    model = Cliente
    template_name = "sales_finances/cliente_confirm_delete.html"
    success_url = reverse_lazy("sales_finances:cliente_list")

    def get_queryset(self):
        return Cliente.objects.filter(tienda=self.request.user.tienda)

    def post(self, request, *args, **kwargs):
        return self.delete(request, *args, **kwargs)

    def delete(self, request, *args, **kwargs):
        self.object = self.get_object()
        self.object.activo = False
        self.object.save()
        return HttpResponseRedirect(self.get_success_url())