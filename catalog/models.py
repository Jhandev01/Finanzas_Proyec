"""
catalog/models.py
Catalogo de productos/servicios por tienda. Sin control de stock/inventario.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from core.models import Tienda
from core.validators import MSG_MAX, MSG_MIN


class Producto(models.Model):
    TIPO_VENTA_CONTADO = "CONTADO"
    TIPO_VENTA_CREDITO = "CREDITO"
    TIPO_VENTA_AMBOS = "AMBOS"
    TIPO_VENTA_CHOICES = [
        (TIPO_VENTA_CONTADO, "Solo contado"),
        (TIPO_VENTA_CREDITO, "Solo credito"),
        (TIPO_VENTA_AMBOS, "Contado y credito"),
    ]

    TIPO_CREDITO_FIN_MES = "FIN_MES"
    TIPO_CREDITO_CUOTAS = "CUOTAS"
    TIPO_CREDITO_AMBOS = "AMBOS"
    TIPO_CREDITO_CHOICES = [
        (TIPO_CREDITO_FIN_MES, "Pago a fin de mes"),
        (TIPO_CREDITO_CUOTAS, "Cuotas mensuales"),
        (TIPO_CREDITO_AMBOS, "Ambas modalidades"),
    ]

    tienda = models.ForeignKey(Tienda, on_delete=models.CASCADE, related_name="productos")
    nombre = models.CharField(max_length=150)
    marca = models.CharField(max_length=100, blank=True)
    descripcion = models.TextField(blank=True)
    unidad_medida = models.CharField(max_length=20, default="UNIDAD")
    proveedor = models.CharField(max_length=150, blank=True)  # simplificado: texto libre
    url_imagen = models.URLField(max_length=500, blank=True)

    precio_contado = models.DecimalField(
        max_digits=12, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"), message=MSG_MIN), MaxValueValidator(Decimal("99999.99"), message=MSG_MAX)])
    precio_credito = models.DecimalField(
        max_digits=12, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"), message=MSG_MIN), MaxValueValidator(Decimal("99999.99"), message=MSG_MAX)])

    tipo_venta_permitida = models.CharField(
        max_length=10, choices=TIPO_VENTA_CHOICES, default=TIPO_VENTA_AMBOS
    )
    tipo_credito_permitido = models.CharField(
        max_length=10, choices=TIPO_CREDITO_CHOICES, default=TIPO_CREDITO_AMBOS
    )

    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nombre"]

    def __str__(self):
        return f"{self.nombre} ({self.tienda.nombre})"

    def clean(self):
        # Los campos que no pasaron su propia validación llegan como None:
        # se comprueban antes de comparar para no provocar un error 500.
        errores = {}
        if self.precio_contado is not None and self.precio_contado <= 0:
            errores["precio_contado"] = "El precio contado debe ser mayor a cero."
        if self.precio_credito is not None and self.precio_credito <= 0:
            errores["precio_credito"] = "El precio crédito debe ser mayor a cero."
        if (not errores and self.precio_contado is not None and self.precio_credito is not None
                and self.precio_credito < self.precio_contado):
            errores["precio_credito"] = "El precio a crédito no puede ser menor que el precio al contado."
        if errores:
            raise ValidationError(errores)
