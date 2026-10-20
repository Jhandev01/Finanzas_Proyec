from django.contrib import admin
from .models import (
    Cliente,
    Venta,
    VentaDetalle,
    CronogramaCuota,
    Mora,
    EstadoCuenta,
    EstadoCuentaDetalle,
    Pago,
    PagoAplicacion,
)

admin.site.register(Cliente)
admin.site.register(Venta)
admin.site.register(VentaDetalle)
admin.site.register(CronogramaCuota)
admin.site.register(Mora)
admin.site.register(EstadoCuenta)
admin.site.register(EstadoCuentaDetalle)
admin.site.register(Pago)
admin.site.register(PagoAplicacion)