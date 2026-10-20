"""
Models for core app
"""
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.translation import gettext_lazy as _

from .validators import validar_ruc, validar_telefono_tienda, validar_texto_minimo


from django.contrib.auth.models import BaseUserManager

class UsuarioManager(BaseUserManager):
    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError('El email es obligatorio')
        email = self.normalize_email(email).strip().lower()
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        return self.create_user(email, password, **extra_fields)

class Tienda(models.Model):
    """
    Model representing a store/business location for multi-tenancy
    """
    nombre = models.CharField(max_length=100, verbose_name="Nombre de la Tienda", validators=[validar_texto_minimo])
    direccion = models.TextField(blank=True, verbose_name="Dirección")
    telefono = models.CharField(max_length=20, blank=True, verbose_name="Teléfono", validators=[validar_telefono_tienda])
    email = models.EmailField(blank=True, verbose_name="Correo Electrónico")
    ruc = models.CharField(
        max_length=20,
        unique=True,
        verbose_name="RUC",
        validators=[validar_ruc],
    )
    activo = models.BooleanField(default=True, verbose_name="Activa")
    fecha_creacion = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de Creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, verbose_name="Fecha de Actualización")

    class Meta:
        verbose_name = "Tienda"
        verbose_name_plural = "Tiendas"
        ordering = ['nombre']

    def __str__(self):
        return self.nombre


class Usuario(AbstractUser):
    """
    Custom User model extending AbstractUser with role and tienda relationship
    """
    ROLE_CHOICES = [
        ('ADMINISTRADOR', 'Administrador'),
        ('GERENTE', 'Gerente'),
        ('VENDEDOR', 'Vendedor'),
        ('CONTADOR', 'Contador'),
        ('CLIENTE', 'Cliente'),
    ]

    # Remove username field since we'll use email or Firebase UID
    username = None

    # Use email as the unique identifier
    email = models.EmailField(_('email address'), unique=True)

    # Additional fields
    telefono = models.CharField(max_length=20, blank=True, verbose_name="Teléfono")
    dni = models.CharField(
        max_length=20,
        blank=True,
        verbose_name="DNI",
        help_text="Documento Nacional de Identidad - almacenado cifrado"
    )
    rol = models.CharField(
        max_length=20,
        choices=ROLE_CHOICES,
        default='CLIENTE',
        verbose_name="Rol"
    )
    # Multi-tenancy: each user belongs to a specific tienda
    tienda = models.ForeignKey(
        Tienda,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='usuarios',
        verbose_name="Tienda"
    )
    # Firebase UID for linking with Firebase Authentication
    firebase_uid = models.CharField(
        max_length=128,
        unique=True,
        null=True,
        blank=True,
        verbose_name="Firebase UID"
    )
    # Tracking fields
    fecha_creacion = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de Creación")
    fecha_actualizacion = models.DateTimeField(auto_now=True, verbose_name="Fecha de Actualización")

    # Use email as the username field for authentication
    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = []  # Email is required by default, but we'll make it optional in forms if needed
    objects = UsuarioManager()

    class Meta:
        verbose_name = "Usuario"
        verbose_name_plural = "Usuarios"

    def __str__(self):
        return self.email

    def get_full_name(self):
        """
        Return the first_name plus the last_name, with a space in between.
        """
        full_name = '%s %s' % (self.first_name, self.last_name)
        return full_name.strip()

    def get_short_name(self):
        """Return the short name for the user."""
        return self.first_name

    @property
    def nombre_completo(self):
        return f"{self.first_name} {self.last_name}".strip()

