"""La carta: categorías y platos."""
from django.core.validators import MinValueValidator
from django.db import models

from .validadores import reducir_imagen, validar_tamano


class Categoria(models.Model):
    nombre = models.CharField(max_length=80, unique=True)
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        app_label = 'restaurante'
        ordering = ['orden', 'nombre']
        verbose_name_plural = 'categorías'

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

    class Meta:
        app_label = 'restaurante'
        ordering = ['categoria__orden', 'nombre']

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        if self.imagen and not self.imagen._committed:  # foto recién subida
            self.imagen = reducir_imagen(self.imagen)
        super().save(*args, **kwargs)
