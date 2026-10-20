"""
Admin configuration for core app
"""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import Usuario, Tienda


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
        ('Configuración de Negocio', {'fields': ('rol', 'tienda', 'firebase_uid')}),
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