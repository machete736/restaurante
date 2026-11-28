"""SaaS: planes, empresas (clientes), sucursales y a qué empresa/sucursales pertenece cada usuario."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils.text import slugify

# Primeros tramos de URL del sistema: una empresa no puede llamarse así (su login vive en /<slug>/).
RESERVADOS = {
    'admin', 'cuentas', 'plataforma', 'static', 'media', 'sucursal', 'dashboard', 'mesas', 'pedidos', 'entregas',
    'reservas', 'items', 'cocina', 'caja', 'reportes', 'configuracion', 'gestion', 'api', 'qr', 'inventario', 'facturas',
}


class Plan(models.Model):
    nombre = models.CharField(max_length=40, unique=True)
    descripcion = models.CharField(max_length=150, blank=True)
    precio = models.DecimalField('Precio mensual (Bs)', max_digits=8, decimal_places=2, validators=[MinValueValidator(0)])
    max_usuarios = models.PositiveSmallIntegerField('Máximo de usuarios', null=True, blank=True, help_text='Vacío = ilimitados.')
    mesas = models.BooleanField('Mesas, meseros, cocina y delivery', default=True)
    inventario = models.BooleanField('Inventario y recetas', default=False)
    reportes_avanzados = models.BooleanField(default=False)
    facturacion = models.BooleanField('Facturación electrónica', default=False)
    admin_crea_usuarios = models.BooleanField('El administrador crea sus usuarios', default=False)
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        app_label = 'restaurante'
        ordering = ['orden', 'precio']
        verbose_name_plural = 'planes'

    def __str__(self):
        return self.nombre


class Empresa(models.Model):
    """Un cliente del SaaS. Entra por /<slug>/ (con su logo y colores)."""

    nombre = models.CharField(max_length=80)
    slug = models.SlugField('Dirección', max_length=50, unique=True, help_text='Se entra por /<dirección>/ (ej. pollos-don-pepe).')
    activa = models.BooleanField(default=True, help_text='Si se desactiva, nadie de la empresa puede entrar.')
    contacto = models.CharField('Contacto (nombre / teléfono)', max_length=120, blank=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'restaurante'
        ordering = ['nombre']

    def __str__(self):
        return self.nombre

    def clean(self):
        self.slug = slugify(self.slug or self.nombre)
        if self.slug in RESERVADOS:
            raise ValidationError({'slug': 'Esa dirección está reservada por el sistema; elige otra.'})


class Sucursal(models.Model):
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name='sucursales')
    nombre = models.CharField(max_length=80)
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name='sucursales')
    activa = models.BooleanField(default=True)
    # Tú decides si su administrador puede crear usuarios aunque el plan no lo incluya.
    admin_crea_usuarios = models.BooleanField('Su administrador puede crear usuarios', default=False)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'restaurante'
        ordering = ['empresa__nombre', 'nombre']
        verbose_name_plural = 'sucursales'
        constraints = [models.UniqueConstraint(fields=['empresa', 'nombre'], name='sucursal_unica_por_empresa')]

    def __str__(self):
        return f'{self.empresa} · {self.nombre}'

    @property
    def disponible(self):
        return self.activa and self.empresa.activa

    @property
    def crea_usuarios(self):
        return self.admin_crea_usuarios or self.plan.admin_crea_usuarios

    def usuarios(self):
        """Personal de la sucursal (sin contar a los dueños de la empresa)."""
        from django.contrib.auth.models import User
        return User.objects.filter(perfil__sucursales=self, perfil__dueno=False)

    def cupo_usuarios(self):
        """Cuántos usuarios activos más se pueden tener (None = ilimitado)."""
        if self.plan.max_usuarios is None:
            return None
        return max(self.plan.max_usuarios - self.usuarios().filter(is_active=True).count(), 0)


class Perfil(models.Model):
    """A qué empresa pertenece un usuario y en qué sucursales trabaja. El dueño entra a todas.
    Los usuarios sin perfil con is_superuser son el dueño del SaaS (panel /plataforma/)."""

    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='perfil')
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name='perfiles')
    sucursales = models.ManyToManyField(Sucursal, blank=True, related_name='perfiles')
    dueno = models.BooleanField('Dueño (ve todas las sucursales)', default=False)

    class Meta:
        app_label = 'restaurante'

    def __str__(self):
        return f'{self.usuario} · {self.empresa}'


def sucursales_de(user):
    """Sucursales a las que puede entrar un usuario (activas y de empresa activa)."""
    qs = Sucursal.objects.select_related('empresa', 'plan').filter(activa=True, empresa__activa=True)
    if user.is_superuser:
        return qs
    perfil = getattr(user, 'perfil', None)
    if perfil is None:
        return qs.none()
    if perfil.dueno:
        return qs.filter(empresa=perfil.empresa_id)
    return qs.filter(perfiles=perfil)
