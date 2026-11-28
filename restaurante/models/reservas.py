"""Reservas de mesa."""
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from ..tenant import PorSucursal, sucursal_actual_id

from .mesas import Mesa
from .validadores import solo_letras, solo_telefono


class Reserva(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente'
        CONFIRMADA = 'confirmada', 'Confirmada'
        LLEGO = 'llego', 'Llegó'
        NO_VINO = 'no_vino', 'No vino'
        CANCELADA = 'cancelada', 'Cancelada'

    ACTIVAS = [Estado.PENDIENTE, Estado.CONFIRMADA]

    sucursal = models.ForeignKey('Sucursal', on_delete=models.PROTECT, default=sucursal_actual_id, editable=False, related_name='+')
    objects = PorSucursal()
    cliente = models.CharField(max_length=100, validators=[solo_letras])
    telefono = models.CharField(max_length=20, blank=True, validators=[solo_telefono])
    fecha = models.DateField()
    hora = models.TimeField()
    personas = models.PositiveSmallIntegerField(default=2, validators=[MinValueValidator(1), MaxValueValidator(50)])
    mesa = models.ForeignKey(Mesa, on_delete=models.SET_NULL, null=True, blank=True, related_name='reservas')
    notas = models.CharField(max_length=200, blank=True, help_text='Cumpleaños, silla de bebé, etc.')
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.PENDIENTE)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'restaurante'
        ordering = ['fecha', 'hora']

    def __str__(self):
        return f'{self.cliente} · {self.fecha:%d/%m} {self.hora:%H:%M}'
