"""La carta: categorías y platos."""
from django.core.validators import MinValueValidator
from django.db import models

from ..tenant import PorCategoria, PorEmpresa, empresa_actual_id

from .validadores import reducir_imagen, validar_tamano


class Categoria(models.Model):
    empresa = models.ForeignKey('Empresa', on_delete=models.PROTECT, default=empresa_actual_id, editable=False, related_name='+')
    nombre = models.CharField(max_length=80)
    orden = models.PositiveSmallIntegerField(default=0)

    objects = PorEmpresa()

    class Meta:
        app_label = 'restaurante'
        ordering = ['orden', 'nombre']
        verbose_name_plural = 'categorías'
        constraints = [models.UniqueConstraint(fields=['empresa', 'nombre'], name='categoria_unica_por_empresa')]

    def __str__(self):
        return self.nombre


class Plato(models.Model):
    categoria = models.ForeignKey(Categoria, on_delete=models.PROTECT, related_name='platos')
    nombre = models.CharField(max_length=120)
    descripcion = models.TextField(blank=True)
    precio = models.DecimalField(max_digits=8, decimal_places=2, validators=[MinValueValidator(0)])
    disponible = models.BooleanField(default=True)
    # shortcut: al reemplazar la foto, la anterior queda en disco; limpiar si el espacio importa.
    imagen = models.ImageField(upload_to='platos/', blank=True, validators=[validar_tamano])
    codigo_producto_sin = models.CharField('Código de producto SIN', max_length=20, blank=True,
                                           help_text='Para la factura. Vacío: se usa el código general de la sucursal.')

    objects = PorCategoria()

    class Meta:
        app_label = 'restaurante'
        ordering = ['categoria__orden', 'nombre']

    def __str__(self):
        return self.nombre

    @property
    def costo(self):
        """Costo de la receta con el último costo de cada insumo (None si no tiene receta)."""
        lineas = list(self.receta.filter(solo_llevar=False).select_related('insumo'))
        return sum((x.costo for x in lineas), 0) if lineas else None

    def save(self, *args, **kwargs):
        if self.imagen and not self.imagen._committed:  # foto recién subida
            self.imagen = reducir_imagen(self.imagen)
        super().save(*args, **kwargs)
