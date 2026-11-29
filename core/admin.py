"""
Admin configuration for core app
"""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.utils import timezone
from django.utils.html import format_html
from .models import RegistroOperacion, Usuario, Tienda

admin.site.site_header = 'CrediLocal · Administración'
admin.site.site_title = 'CrediLocal'
admin.site.index_title = 'Panel de administración'


@admin.register(RegistroOperacion)
class RegistroOperacionAdmin(admin.ModelAdmin):
    """La bitácora es de solo lectura: nadie puede crear, editar ni borrar registros desde el admin."""
    list_display = ('momento', 'usuario_email', 'tienda', 'accion_color', 'entidad', 'descripcion', 'ip')
    list_filter = ('tienda', 'accion', 'entidad')
    list_select_related = ('tienda',)
    list_per_page = 25
    search_fields = ('usuario_email', 'descripcion')
    search_help_text = 'Escribe una parte del correo del usuario o de la descripción.'
    date_hierarchy = 'fecha_hora'
    empty_value_display = '—'

    @admin.display(description='Fecha y hora', ordering='fecha_hora')
    def momento(self, registro):
        return timezone.localtime(registro.fecha_hora).strftime('%d/%m/%Y %H:%M:%S')

    @admin.display(description='Acción', ordering='accion')
    def accion_color(self, registro):
        return format_html('<span class="accion accion-{}">{}</span>',
                           registro.accion.lower(), registro.get_accion_display())

    def changelist_view(self, request, extra_context=None):
        return super().changelist_view(request, {'title': 'Bitácora de operaciones', **(extra_context or {})})

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class UsuarioAdmin(UserAdmin):
    """
    Admin configuration for Usuario model
    """
    list_display = ('email', 'first_name', 'last_name', 'rol', 'tienda', 'is_staff', 'is_active')
    list_filter = ('rol', 'tienda', 'is_staff', 'is_active')
    fieldsets = (
        (None, {'fields': ('email', 'password')}),
        ('Información Personal', {'fields': ('first_name', 'last_name', 'telefono', 'dni')}),
        ('Permisos', {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        ('Información Importante', {'fields': ('last_login', 'date_joined')}),
        ('Configuración de Negocio', {'fields': ('rol', 'tienda')}),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('email', 'password1', 'password2', 'first_name', 'last_name', 'telefono', 'dni', 'rol', 'tienda'),
        }),
    )
    search_fields = ('email', 'first_name', 'last_name', 'dni')
    ordering = ('email',)


@admin.register(Tienda)
class TiendaAdmin(admin.ModelAdmin):
    """
    Admin configuration for Tienda model
    """
    list_display = ('nombre', 'ruc', 'activo', 'fecha_creacion')
    list_filter = ('activo', 'fecha_creacion')
    search_fields = ('nombre', 'ruc')
    ordering = ('nombre',)


# Re-register Usuario admin
from django.contrib.auth.models import User
try:
    admin.site.unregister(User)
except admin.sites.NotRegistered:
    pass
admin.site.register(Usuario, UsuarioAdmin)