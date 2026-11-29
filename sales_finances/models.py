"""
sales_finances/models.py
Clientes con su linea de credito, ventas, cronogramas de cuotas (metodo frances),
mora, estados de cuenta y pagos con imputacion por prelacion.
"""
import datetime
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator

from core.models import Tienda
from core.validators import MSG_MAX, MSG_MIN, MSG_TASA_MAX, MSG_TASA_MIN, validar_celular, validar_dni, validar_nombre_persona
from catalog.models import Producto


TIPO_TASA_NOMINAL = "NOMINAL"
TIPO_TASA_EFECTIVA = "EFECTIVA"
TIPO_TASA_CHOICES = [
    (TIPO_TASA_NOMINAL, "Nominal"),
    (TIPO_TASA_EFECTIVA, "Efectiva"),
]

# Capitalizacion de la tasa NOMINAL: cuantas veces al anio se capitalizan los intereses.
# Se guarda el nombre del periodo; CAPITALIZACION_PERIODOS_ANIO da los periodos por anio (m)
# para convertir TNA -> TEA con  TEA = (1 + TNA/m)^m - 1.
CAPITALIZACION_CHOICES = [
    ("DIARIA", "Diaria"),
    ("QUINCENAL", "Quincenal"),
    ("MENSUAL", "Mensual"),
    ("BIMESTRAL", "Bimestral"),
    ("TRIMESTRAL", "Trimestral"),
    ("SEMESTRAL", "Semestral"),
    ("ANUAL", "Anual"),
]
CAPITALIZACION_PERIODOS_ANIO = {
    "DIARIA": 360, "QUINCENAL": 24, "MENSUAL": 12, "BIMESTRAL": 6,
    "TRIMESTRAL": 4, "SEMESTRAL": 2, "ANUAL": 1,
}


class Cliente(models.Model):
    """Cliente de una tienda con su linea de credito pactada directamente en el modelo
    (version simplificada: sin historico de configuraciones)."""

    tienda = models.ForeignKey(Tienda, on_delete=models.CASCADE, related_name="clientes")
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="cliente_perfil",
    )
    nombres = models.CharField(max_length=100, validators=[validar_nombre_persona])
    apellidos = models.CharField(max_length=100, validators=[validar_nombre_persona])
    documento = models.CharField(max_length=30, validators=[validar_dni])
    telefono = models.CharField(max_length=30, blank=True, validators=[validar_celular])

    # --- Linea de credito pactada ---
    moneda = models.CharField(
        max_length=3, default="PEN",
        validators=[RegexValidator(r"^[A-Z]{3}$", "La moneda debe ser un código de 3 letras mayúsculas (ej.: PEN).")],
    )
    tasa_interes = models.DecimalField(
        max_digits=18, decimal_places=7,
        validators=[MinValueValidator(Decimal("0.0001"), message=MSG_TASA_MIN), MaxValueValidator(Decimal("3"), message=MSG_TASA_MAX)],
        help_text="Decimal anual: 0.10 = 10 %",
    )
    tipo_tasa_interes = models.CharField(
        max_length=10, choices=TIPO_TASA_CHOICES, default=TIPO_TASA_EFECTIVA
    )
    tasa_moratoria = models.DecimalField(
        max_digits=18, decimal_places=7,
        validators=[MinValueValidator(Decimal("0.0001"), message=MSG_TASA_MIN), MaxValueValidator(Decimal("3"), message=MSG_TASA_MAX)],
        help_text="Decimal anual: 0.15 = 15 %",
    )
    tipo_tasa_moratoria = models.CharField(
        max_length=10, choices=TIPO_TASA_CHOICES, default=TIPO_TASA_EFECTIVA
    )
    limite_credito = models.DecimalField(
        max_digits=12, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"), message=MSG_MIN), MaxValueValidator(Decimal("1000000"), message=MSG_MAX)],
    )
    max_meses_credito = models.PositiveSmallIntegerField(
        default=1, validators=[MinValueValidator(1, message=MSG_MIN), MaxValueValidator(36, message=MSG_MAX)],
    )
    capitalizacion = models.CharField(
        # Norma del curso (U1-07, diapositivas 9 y 23): si no se indica, la capitalización es diaria.
        max_length=10, choices=CAPITALIZACION_CHOICES, default="DIARIA",
        help_text="Solo aplica cuando la tasa de interes es nominal",
    )
    dia_corte = models.PositiveSmallIntegerField(
        help_text="Dia del mes (1-31)", validators=[MinValueValidator(1, message=MSG_MIN), MaxValueValidator(31, message=MSG_MAX)])
    hora_corte = models.TimeField(default=datetime.time(23, 59), help_text="Hora del dia de corte")
    dia_pago = models.PositiveSmallIntegerField(
        help_text="Dia del mes (1-31)", validators=[MinValueValidator(1, message=MSG_MIN), MaxValueValidator(31, message=MSG_MAX)])

    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("tienda", "documento")

    def __str__(self):
        return f"{self.nombres} {self.apellidos}"

    @property
    def saldo_utilizado(self):
        pendientes = self.ventas.exclude(estado__in=["PAGADA", "ANULADA"])
        return sum((v.monto_total for v in pendientes), Decimal("0.00"))

    @property
    def credito_disponible(self):
        return self.limite_credito - self.saldo_utilizado


# Condiciones del crédito que fija la tienda y que el cliente debe aceptar.
CAMPOS_CONDICIONES = [
    "moneda", "limite_credito", "max_meses_credito",
    "tasa_interes", "tipo_tasa_interes", "capitalizacion",
    "tasa_moratoria", "tipo_tasa_moratoria",
    "dia_corte", "hora_corte", "dia_pago",
]


class SolicitudCredito(models.Model):
    """
    Inscripción de una persona que quiere crédito en una tienda.
    Se guarda aparte de Cliente: mientras no acepte las condiciones de la tienda,
    no tiene crédito y no entra en ningún cálculo (ver inscripcion.py).
    Al final queda como constancia de las condiciones que aceptó.
    """

    class Estado(models.TextChoices):
        PENDIENTE = "PENDIENTE", "En revisión"
        RECHAZADA = "RECHAZADA", "Rechazada"
        POR_ACEPTAR = "POR_ACEPTAR", "Condiciones por aceptar"
        NO_ACEPTADA = "NO_ACEPTADA", "Condiciones no aceptadas"
        ACEPTADA = "ACEPTADA", "Condiciones aceptadas"

    # Estados en los que le toca actuar a la tienda.
    POR_REVISAR = (Estado.PENDIENTE, Estado.NO_ACEPTADA)

    tienda = models.ForeignKey(Tienda, on_delete=models.PROTECT, related_name="solicitudes")
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="solicitud_credito")
    nombres = models.CharField(max_length=100, validators=[validar_nombre_persona])
    apellidos = models.CharField(max_length=100, validators=[validar_nombre_persona])
    documento = models.CharField(max_length=30, validators=[validar_dni])
    telefono = models.CharField(max_length=30, validators=[validar_celular])
    fecha_consentimiento = models.DateTimeField(help_text="Cuándo autorizó el uso de sus datos personales")

    estado = models.CharField(max_length=15, choices=Estado.choices, default=Estado.PENDIENTE)
    motivo_rechazo = models.CharField(max_length=255, blank=True)
    revisado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="solicitudes_revisadas")
    fecha_revision = models.DateTimeField(null=True, blank=True)
    fecha_respuesta = models.DateTimeField(null=True, blank=True, help_text="Cuándo respondió a las condiciones")
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    # Condiciones propuestas por la tienda (vacías hasta que las fija).
    version = models.PositiveIntegerField(default=0, help_text="Aumenta cada vez que la tienda cambia las condiciones")
    moneda = models.CharField(max_length=3, default="PEN")
    limite_credito = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    max_meses_credito = models.PositiveSmallIntegerField(null=True, blank=True)
    tasa_interes = models.DecimalField(max_digits=18, decimal_places=7, null=True, blank=True)
    tipo_tasa_interes = models.CharField(
        max_length=10, choices=TIPO_TASA_CHOICES, default=TIPO_TASA_EFECTIVA)
    capitalizacion = models.CharField(max_length=10, choices=CAPITALIZACION_CHOICES, default="DIARIA")
    tasa_moratoria = models.DecimalField(max_digits=18, decimal_places=7, null=True, blank=True)
    tipo_tasa_moratoria = models.CharField(
        max_length=10, choices=TIPO_TASA_CHOICES, default=TIPO_TASA_EFECTIVA)
    dia_corte = models.PositiveSmallIntegerField(null=True, blank=True)
    hora_corte = models.TimeField(null=True, blank=True)
    dia_pago = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["-fecha_creacion"]
        verbose_name = "Solicitud de crédito"
        verbose_name_plural = "Solicitudes de crédito"

    def __str__(self):
        return f"{self.nombres} {self.apellidos}"

    def condiciones(self):
        return {campo: getattr(self, campo) for campo in CAMPOS_CONDICIONES}

    def cliente_con_el_mismo_dni(self):
        """Cliente de la misma tienda con ese DNI (activo o dado de baja), o None."""
        return Cliente.objects.filter(tienda_id=self.tienda_id, documento=self.documento).first()

    def marcar_revision(self, usuario):
        self.revisado_por = usuario
        self.fecha_revision = timezone.now()

    def _tasa_legible(self, tasa, tipo):
        if tasa is None:
            return ""
        texto = f"{format((tasa * 100).normalize(), 'f')} % {'nominal' if tipo == TIPO_TASA_NOMINAL else 'efectiva'} anual"
        if tipo == TIPO_TASA_NOMINAL:
            texto += f", capitalización {self.get_capitalizacion_display().lower()}"
        return texto

    @property
    def tasa_interes_legible(self):
        return self._tasa_legible(self.tasa_interes, self.tipo_tasa_interes)

    @property
    def tasa_moratoria_legible(self):
        return self._tasa_legible(self.tasa_moratoria, self.tipo_tasa_moratoria)


class Venta(models.Model):
    TIPO_PAGO_FIN_MES = "FIN_MES"
    TIPO_PAGO_CUOTAS = "CUOTAS"
    TIPO_PAGO_CHOICES = [
        (TIPO_PAGO_FIN_MES, "Fin de mes"),
        (TIPO_PAGO_CUOTAS, "Cuotas"),
    ]
    ESTADO_CHOICES = [
        ("PENDIENTE", "Pendiente"),
        ("PARCIAL", "Parcial"),
        ("PAGADA", "Pagada"),
        ("MORA", "En mora"),
        ("ANULADA", "Anulada"),
    ]

    tienda = models.ForeignKey(Tienda, on_delete=models.PROTECT, related_name="ventas")
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="ventas")
    usuario_registro = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    fecha_hora = models.DateTimeField(auto_now_add=True)

    tipo_pago = models.CharField(max_length=10, choices=TIPO_PAGO_CHOICES)
    num_cuotas = models.PositiveSmallIntegerField(default=1)
    moneda = models.CharField(max_length=3, default="PEN")
    monto_total = models.DecimalField(max_digits=12, decimal_places=2)

    fecha_corte_aplicable = models.DateField()
    fecha_primer_vencimiento = models.DateField()
    dias_gracia_primer_periodo = models.PositiveSmallIntegerField(default=0)

    # --- Condiciones pactadas AL MOMENTO de la venta (no cambian si luego se edita al cliente) ---
    tasa_interes_pactada = models.DecimalField(
        max_digits=18, decimal_places=7, default=0,
        help_text="Tasa compensatoria vigente cuando se hizo la venta (decimal anual: 0.10 = 10 %)",
    )
    tipo_tasa_interes_pactada = models.CharField(max_length=10, choices=TIPO_TASA_CHOICES, default=TIPO_TASA_EFECTIVA)
    tasa_moratoria_pactada = models.DecimalField(
        max_digits=18, decimal_places=7, default=0,
        help_text="Tasa moratoria vigente cuando se hizo la venta (decimal anual)",
    )
    tipo_tasa_moratoria_pactada = models.CharField(max_length=10, choices=TIPO_TASA_CHOICES, default=TIPO_TASA_EFECTIVA)
    capitalizacion_pactada = models.CharField(max_length=10, choices=CAPITALIZACION_CHOICES, default="DIARIA")

    estado = models.CharField(max_length=10, choices=ESTADO_CHOICES, default="PENDIENTE")

    class Meta:
        ordering = ["-fecha_hora"]

    def __str__(self):
        return f"Venta #{self.pk} - {self.cliente}"


class VentaDetalle(models.Model):
    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name="detalles")
    producto = models.ForeignKey(Producto, on_delete=models.PROTECT)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2, default=1)
    precio_unitario = models.DecimalField(max_digits=12, decimal_places=2)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)

    def __str__(self):
        return f"{self.producto} x {self.cantidad}"


class CronogramaCuota(models.Model):
    """Cronograma generado con el metodo frances vencido (base 30/360)."""

    ESTADO_CHOICES = [
        ("PENDIENTE", "Pendiente"),
        ("PARCIAL", "Parcial"),
        ("PAGADA", "Pagada"),
        ("MORA", "En mora"),
    ]

    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name="cuotas")
    num_cuota = models.PositiveSmallIntegerField()
    fecha_vencimiento = models.DateField()
    dias_periodo = models.PositiveSmallIntegerField(default=30)

    saldo_capital_inicial = models.DecimalField(max_digits=12, decimal_places=2)
    cuota_capital = models.DecimalField(max_digits=12, decimal_places=2)
    cuota_interes = models.DecimalField(max_digits=12, decimal_places=2)
    cuota_total = models.DecimalField(max_digits=12, decimal_places=2)
    saldo_capital_final = models.DecimalField(max_digits=12, decimal_places=2)

    monto_pagado = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    estado = models.CharField(max_length=10, choices=ESTADO_CHOICES, default="PENDIENTE")

    class Meta:
        unique_together = ("venta", "num_cuota")
        ordering = ["venta", "num_cuota"]

    def __str__(self):
        return f"Cuota {self.num_cuota} - Venta #{self.venta_id}"


class Mora(models.Model):
    ESTADO_CHOICES = [("PENDIENTE", "Pendiente"), ("PARCIAL", "Parcial"), ("PAGADA", "Pagada")]

    # Referencia polimorfica controlada: se llena venta O cuota, nunca ambas.
    venta = models.ForeignKey(
        Venta, null=True, blank=True, on_delete=models.CASCADE, related_name="moras_venta"
    )
    cuota = models.ForeignKey(
        CronogramaCuota, null=True, blank=True, on_delete=models.CASCADE, related_name="moras_cuota"
    )
    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name="moras")

    fecha_inicio_mora = models.DateField()
    fecha_calculo = models.DateField()
    dias_mora = models.PositiveIntegerField()
    saldo_capital_vencido = models.DecimalField(max_digits=12, decimal_places=2)
    tasa_moratoria_aplicada = models.DecimalField(max_digits=18, decimal_places=7)
    interes_moratorio_calculado = models.DecimalField(max_digits=12, decimal_places=2)
    interes_moratorio_pagado = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    estado = models.CharField(max_length=10, choices=ESTADO_CHOICES, default="PENDIENTE")
    creado_en = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Mora {self.dias_mora}d - {self.cliente}"


class EstadoCuenta(models.Model):
    ESTADO_CHOICES = [
        ("GENERADO", "Generado"),
        ("PAGADO", "Pagado"),
        ("PARCIAL", "Parcial"),
        ("VENCIDO", "Vencido"),
    ]

    tienda = models.ForeignKey(Tienda, on_delete=models.CASCADE, related_name="estados_cuenta_tienda")
    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name="estados_cuenta_cliente")
    fecha_corte = models.DateField()
    fecha_pago_pactada = models.DateField()

    saldo_anterior = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    cargos_nuevos = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    interes_compensatorio = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    interes_moratorio = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_a_pagar = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    estado = models.CharField(max_length=10, choices=ESTADO_CHOICES, default="GENERADO")
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("cliente", "fecha_corte")

    def __str__(self):
        return f"Estado de cuenta {self.cliente} - {self.fecha_corte}"


class EstadoCuentaDetalle(models.Model):
    TIPO_ITEM_CHOICES = [
        ("COMPRA", "Compra"),
        ("CUOTA", "Cuota"),
        ("INTERES_COMP", "Interes compensatorio"),
        ("MORA", "Mora"),
    ]

    estado_cuenta = models.ForeignKey(
        EstadoCuenta, on_delete=models.CASCADE, related_name="detalles_estado_cuenta"
    )
    tipo_item = models.CharField(max_length=15, choices=TIPO_ITEM_CHOICES)
    venta = models.ForeignKey(Venta, null=True, blank=True, on_delete=models.SET_NULL)
    cuota = models.ForeignKey(CronogramaCuota, null=True, blank=True, on_delete=models.SET_NULL)
    mora = models.ForeignKey(Mora, null=True, blank=True, on_delete=models.SET_NULL)
    descripcion = models.CharField(max_length=255, blank=True)
    monto = models.DecimalField(max_digits=12, decimal_places=2)

    def __str__(self):
        return f"{self.tipo_item}: {self.monto}"


class Pago(models.Model):
    METODO_CHOICES = [
        ("EFECTIVO", "Efectivo"),
        ("TRANSFERENCIA", "Transferencia"),
        ("TARJETA", "Tarjeta"),
        ("YAPE", "Yape"),
        ("PLIN", "Plin"),
        ("OTRO", "Otro"),
    ]

    tienda = models.ForeignKey(Tienda, on_delete=models.PROTECT, related_name="pagos")
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="pagos")
    usuario_registro = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    fecha_hora = models.DateTimeField(auto_now_add=True)
    monto_pagado = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"), message=MSG_MIN)])
    moneda = models.CharField(max_length=3, default="PEN")
    metodo_pago = models.CharField(max_length=20, choices=METODO_CHOICES, default="EFECTIVO")
    referencia = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["-fecha_hora"]

    def __str__(self):
        return f"Pago #{self.pk} - {self.cliente} - {self.monto_pagado}"


class PagoAplicacion(models.Model):
    """Detalle de imputacion: cada fila es una porcion del pago aplicada
    a un concepto respetando el orden 1=Mora, 2=Interes compensatorio, 3=Capital."""

    ORDEN_MORA = 1
    ORDEN_INTERES = 2
    ORDEN_CAPITAL = 3
    ORDEN_CHOICES = [(ORDEN_MORA, "Mora"), (ORDEN_INTERES, "Interes compensatorio"), (ORDEN_CAPITAL, "Capital")]

    TIPO_MORA = "MORA"
    TIPO_INTERES = "INTERES_COMPENSATORIO"
    TIPO_CAPITAL = "CAPITAL"
    TIPO_CHOICES = [
        (TIPO_MORA, "Mora"),
        (TIPO_INTERES, "Interes compensatorio"),
        (TIPO_CAPITAL, "Capital"),
    ]

    pago = models.ForeignKey(Pago, on_delete=models.CASCADE, related_name="aplicaciones")
    orden_prelacion = models.PositiveSmallIntegerField(choices=ORDEN_CHOICES)
    tipo_aplicacion = models.CharField(max_length=25, choices=TIPO_CHOICES)
    mora = models.ForeignKey(Mora, null=True, blank=True, on_delete=models.SET_NULL)
    cuota = models.ForeignKey(CronogramaCuota, null=True, blank=True, on_delete=models.SET_NULL)
    venta = models.ForeignKey(Venta, null=True, blank=True, on_delete=models.SET_NULL)
    monto_aplicado = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        ordering = ["orden_prelacion"]

    def __str__(self):
        return f"{self.tipo_aplicacion}: {self.monto_aplicado}"