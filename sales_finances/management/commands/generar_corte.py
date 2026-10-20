from django.core.management.base import BaseCommand
from sales_finances.services import generar_corte

class Command(BaseCommand):
    help = 'Genera el corte de mora y estado de cuenta para todas las tiendas activas'

    def add_arguments(self, parser):
        parser.add_argument(
            '--tienda',
            type=str,
            help='RUC de la tienda para la cual generar el corte (opcional)'
        )
        parser.add_argument(
            '--fecha',
            type=str,
            help='Fecha de corte en formato YYYY-MM-DD (opcional, por defecto hoy)'
        )

    def handle(self, *args, **options):
        tienda_ruc = options.get('tienda')
        fecha_str = options.get('fecha')

        tienda = None
        if tienda_ruc:
            from sales_finances.models import Tienda
            try:
                tienda = Tienda.objects.get(ruc=tienda_ruc)
            except Tienda.DoesNotExist:
                self.stdout.write(
                    self.style.ERROR(f'No se encontró tienda con RUC {tienda_ruc}')
                )
                return

        fecha_corte = None
        if fecha_str:
            from datetime import datetime
            try:
                fecha_corte = datetime.strptime(fecha_str, '%Y-%m-%d').date()
            except ValueError:
                self.stdout.write(
                    self.style.ERROR('Formato de fecha inválido. Use YYYY-MM-DD')
                )
                return

        resultado = generar_corte(tienda=tienda, fecha_corte=fecha_corte)

        self.stdout.write(
            self.style.SUCCESS(
                f'Corte generado exitosamente:\n'
                f'- Moras creadas: {resultado["moras_creadas"]}\n'
                f'- Moras actualizadas: {resultado["moras_actualizadas"]}\n'
                f'- Estados de cuenta generados: {resultado["estados_cuenta_generados"]}\n'
                f'  (Creados: {resultado["estados_cuenta_creados"]}, Actualizados: {resultado["estados_cuenta_actualizados"]})'
            )
        )