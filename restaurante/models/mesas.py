"""Mesas del salón."""
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Mesa(models.Model):
    numero = models.PositiveSmallIntegerField(unique=True, validators=[MinValueValidator(1), MaxValueValidator(999)])
    capacidad = models.PositiveSmallIntegerField(default=4, validators=[MinValueValidator(1), MaxValueValidator(20)])
    activa = models.BooleanField(default=True)

    class Meta:
        app_label = 'restaurante'
        ordering = ['numero']

    def __str__(self):
        return f'Mesa {self.numero}'
