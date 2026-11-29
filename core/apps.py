from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'
    verbose_name = 'Usuarios, tiendas y bitácora'

    def ready(self):
        # Activa la bitácora de operaciones (inicios de sesión, altas, bajas, ventas, pagos).
        from .auditoria import conectar_senales
        conectar_senales()
