"""Mesas del salón."""
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from ..tenant import PorSucursal, sucursal_actual_id


class Mesa(models.Model):
    sucursal = models.ForeignKey('Sucursal', on_delete=models.PROTECT, default=sucursal_actual_id, editable=False, related_name='+')
    numero = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(999)])
    capacidad = models.PositiveSmallIntegerField(default=4, validators=[MinValueValidator(1), MaxValueValidator(20)])
    activa = models.BooleanField(default=True)

    objects = PorSucursal()

    class Meta:
        app_label = 'restaurante'
        ordering = ['numero']
        constraints = [models.UniqueConstraint(fields=['sucursal', 'numero'], name='mesa_unica_por_sucursal')]

    def __str__(self):
        return f'Mesa {self.numero}'
