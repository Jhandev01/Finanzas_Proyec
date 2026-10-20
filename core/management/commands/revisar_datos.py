"""
python manage.py revisar_datos

SOLO LECTURA: revisa las tiendas, clientes y productos ya guardados con las mismas reglas
que los formularios (DNI, celular, RUC, tasas, precios...) y muestra cuáles hay que corregir.
No modifica ni borra nada.
"""
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand

from catalog.models import Producto
from core.models import Tienda
from sales_finances.models import Cliente


class Command(BaseCommand):
    help = "Lista los registros guardados que no cumplen las reglas de validación (solo lectura)."

    def handle(self, *args, **options):
        total = 0
        grupos = (
            ("Tienda", Tienda.objects.all().order_by("id"), lambda o: f"{o.nombre} (RUC {o.ruc})"),
            ("Cliente", Cliente.objects.all().order_by("id"), lambda o: f"{o.nombres} {o.apellidos} (DNI {o.documento})"),
            ("Producto", Producto.objects.all().order_by("id"), lambda o: o.nombre),
        )
        for nombre, queryset, descripcion in grupos:
            for objeto in queryset:
                try:
                    objeto.full_clean(validate_unique=False)
                except ValidationError as error:
                    total += 1
                    self.stdout.write(self.style.WARNING(f"{nombre} #{objeto.pk} - {descripcion(objeto)}"))
                    for campo, mensajes in error.message_dict.items():
                        for mensaje in mensajes:
                            self.stdout.write(f"    · {campo}: {mensaje}")
        if total:
            self.stdout.write(self.style.WARNING(f"\n{total} registro(s) con datos que corregir (edítalos desde la web)."))
        else:
            self.stdout.write(self.style.SUCCESS("Todos los datos cumplen las reglas."))
