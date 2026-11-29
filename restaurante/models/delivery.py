"""Repartidores de la sucursal (propios o externos). El pedido guarda quién lo llevó y cuánto se le paga por el viaje."""
from django.db import models

from ..tenant import PorSucursal, sucursal_actual_id
from .validadores import solo_letras, solo_telefono


class Repartidor(models.Model):
    sucursal = models.ForeignKey('Sucursal', on_delete=models.CASCADE, default=sucursal_actual_id, editable=False, related_name='+')
    nombre = models.CharField(max_length=80, validators=[solo_letras])
    telefono = models.CharField('Celular (WhatsApp)', max_length=20, validators=[solo_telefono])
    externo = models.BooleanField('Es externo (no es personal del local)', default=True)
    activo = models.BooleanField(default=True)

    objects = PorSucursal()

    class Meta:
        app_label = 'restaurante'
        ordering = ['-activo', 'nombre']
        verbose_name_plural = 'repartidores'
        constraints = [models.UniqueConstraint(fields=['sucursal', 'nombre'], name='repartidor_unico')]

    def __str__(self):
        return self.nombre
