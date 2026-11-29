"""
Inscripción de clientes con aprobación de la tienda.

  1. registro:              la persona crea su cuenta (correo y contraseña) y elige una tienda.
  2. mi_solicitud:          mientras la tienda revisa, solo ve el estado de su solicitud.
  3. solicitud_detalle:     el administrador de ESA tienda la rechaza o fija las condiciones.
  4. responder_condiciones: la persona acepta o no las condiciones.
  5. Solo al aceptar se crea el Cliente, y recién entonces se le puede vender al crédito.

Inscribirse no da crédito: el límite, las tasas y las fechas los decide la tienda (punto 3
del enunciado). Cada paso queda en la bitácora mediante las señales de core/auditoria.py.
"""
from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from core.models import Usuario

from .forms import CondicionesForm, DatosSolicitudForm, RechazoForm, RegistroForm
from .models import CAMPOS_CONDICIONES, Cliente, SolicitudCredito
from .permissions import admin_tienda_requerido

Estado = SolicitudCredito.Estado


# ---------------------------------------------------------------------------
# La persona que se inscribe
# ---------------------------------------------------------------------------

@sensitive_post_parameters("password1", "password2")
def registro(request):
    if request.user.is_authenticated:
        return redirect("home")

    form = RegistroForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        datos = form.cleaned_data
        try:
            with transaction.atomic():
                # El rol siempre es CLIENTE: no se toma nada más de lo que envía el navegador.
                usuario = Usuario.objects.create_user(
                    email=datos["email"], password=datos["password1"], rol="CLIENTE", tienda=datos["tienda"],
                    first_name=datos["nombres"], last_name=datos["apellidos"],
                )
                # Se inicia la sesión antes de guardar la solicitud para que la bitácora registre su autor.
                auth_login(request, usuario)
                solicitud = form.save(commit=False)
                solicitud.usuario = usuario
                solicitud.fecha_consentimiento = timezone.now()
                solicitud.save()
        except IntegrityError:
            # Dos personas enviaron el mismo correo a la vez.
            form.add_error("email", "Ya existe una cuenta con este correo electrónico.")
        else:
            request.session.set_expiry(0)      # la sesión termina al cerrar el navegador
            return redirect("sales_finances:mi_solicitud")

    return render(request, "sales_finances/registro.html", {"form": form})


@login_required
def mi_solicitud(request):
    solicitud = SolicitudCredito.objects.select_related("tienda").filter(usuario=request.user).first()
    if solicitud is None or solicitud.estado == Estado.ACEPTADA:
        return redirect("sales_finances:dashboard_cliente")

    # Solo una solicitud rechazada se puede corregir y volver a enviar.
    form = None
    if solicitud.estado == Estado.RECHAZADA:
        form = DatosSolicitudForm(request.POST or None, instance=solicitud)
        if request.method == "POST" and form.is_valid():
            solicitud = form.save(commit=False)
            solicitud.estado = Estado.PENDIENTE
            solicitud.motivo_rechazo = ""
            solicitud.fecha_respuesta = None
            with transaction.atomic():
                solicitud.save()
                Usuario.objects.filter(pk=request.user.pk).update(
                    first_name=solicitud.nombres, last_name=solicitud.apellidos)
            messages.success(request, "Enviaste tu solicitud otra vez. La tienda la revisará.")
            return redirect("sales_finances:mi_solicitud")

    return render(request, "sales_finances/mi_solicitud.html", {"solicitud": solicitud, "form": form})


@login_required
@require_POST
def responder_condiciones(request):
    with transaction.atomic():
        solicitud = (SolicitudCredito.objects.select_for_update().select_related("tienda")
                     .filter(usuario=request.user).first())
        if solicitud is None or solicitud.estado != Estado.POR_ACEPTAR:
            return redirect("sales_finances:mi_solicitud")

        # Solo se puede responder a las condiciones que la persona tuvo en pantalla.
        if request.POST.get("version") != str(solicitud.version):
            messages.error(request, "La tienda cambió las condiciones. Revísalas otra vez antes de responder.")
            return redirect("sales_finances:mi_solicitud")

        accion = request.POST.get("accion")
        if accion == "no_aceptar":
            solicitud.estado = Estado.NO_ACEPTADA
            solicitud.fecha_respuesta = timezone.now()
            solicitud.save()
            messages.success(request, "No aceptaste las condiciones. La tienda puede enviarte otra propuesta.")
            return redirect("sales_finances:mi_solicitud")
        if accion != "aceptar":
            return redirect("sales_finances:mi_solicitud")

        if solicitud.cliente_con_el_mismo_dni() is not None:
            # Alguien registró ese DNI después de la aprobación: lo resuelve la tienda, sin vincular cuentas.
            solicitud.estado = Estado.PENDIENTE
            solicitud.save()
            messages.error(request, "La tienda necesita revisar tus datos otra vez antes de activar tu crédito.")
            return redirect("sales_finances:mi_solicitud")

        Cliente.objects.create(
            tienda=solicitud.tienda, usuario=request.user,
            nombres=solicitud.nombres, apellidos=solicitud.apellidos,
            documento=solicitud.documento, telefono=solicitud.telefono,
            **solicitud.condiciones(),
        )
        solicitud.estado = Estado.ACEPTADA
        solicitud.fecha_respuesta = timezone.now()
        solicitud.save()

    messages.success(request, "Aceptaste las condiciones. Tu crédito ya está activo.")
    return redirect("sales_finances:dashboard_cliente")


# ---------------------------------------------------------------------------
# El administrador de la tienda
# ---------------------------------------------------------------------------

@login_required
@admin_tienda_requerido
def solicitud_list(request):
    solicitudes = SolicitudCredito.objects.filter(tienda=request.user.tienda)
    return render(request, "sales_finances/solicitud_list.html", {
        "por_revisar": solicitudes.filter(estado__in=SolicitudCredito.POR_REVISAR).order_by("fecha_creacion"),
        "demas": solicitudes.exclude(estado__in=SolicitudCredito.POR_REVISAR)[:100],
    })


@login_required
@admin_tienda_requerido
def solicitud_detalle(request, pk):
    with transaction.atomic():
        solicitud = get_object_or_404(
            SolicitudCredito.objects.select_for_update().select_related("usuario"),
            pk=pk, tienda=request.user.tienda)
        existente = solicitud.cliente_con_el_mismo_dni()
        editable = solicitud.estado in (Estado.PENDIENTE, Estado.POR_ACEPTAR, Estado.NO_ACEPTADA)
        accion = request.POST.get("accion") if request.method == "POST" else None

        if accion and not editable:
            messages.error(request, "Esta solicitud ya no se puede modificar.")
            return redirect("sales_finances:solicitud_list")

        form = CondicionesForm(request.POST if accion == "aprobar" else None, solicitud=solicitud)
        rechazo = RechazoForm(request.POST if accion == "rechazar" else None)

        if accion == "aprobar" and existente is None and form.is_valid():
            for campo in CAMPOS_CONDICIONES:
                setattr(solicitud, campo, form.cleaned_data[campo])
            solicitud.estado = Estado.POR_ACEPTAR
            solicitud.version += 1
            solicitud.motivo_rechazo = ""
            solicitud.fecha_respuesta = None
            solicitud.marcar_revision(request.user)
            solicitud.save()
            messages.success(request, f"Enviaste las condiciones a {solicitud}. "
                                      "Podrás venderle al crédito cuando las acepte.")
            return redirect("sales_finances:solicitud_list")

        if accion == "rechazar" and rechazo.is_valid():
            solicitud.estado = Estado.RECHAZADA
            solicitud.motivo_rechazo = rechazo.cleaned_data["motivo"]
            solicitud.marcar_revision(request.user)
            solicitud.save()
            messages.success(request, f"Rechazaste la solicitud de {solicitud}. Verá el motivo al ingresar.")
            return redirect("sales_finances:solicitud_list")

    repetidas = (SolicitudCredito.objects.filter(tienda=solicitud.tienda, documento=solicitud.documento)
                 .exclude(pk=solicitud.pk).select_related("usuario"))
    return render(request, "sales_finances/solicitud_detalle.html", {
        "solicitud": solicitud, "form": form, "rechazo": rechazo,
        "existente": existente, "repetidas": repetidas, "editable": editable,
    })
