"""Inventario y recetas.

- Insumo: catálogo de la empresa (carne, papa, gaseosa 500 ml...) con su unidad y último costo.
- RecetaLinea: cuánto insumo lleva cada plato (en la unidad del insumo). Productos de reventa: 1 u del insumo.
- Existencia: stock de cada insumo en cada sucursal (y su mínimo para alertar).
- Movimiento: kárdex por sucursal (compras, ventas, ajustes por conteo, mermas). Las ventas descuentan
  cuando el plato sale a cocina o se vende en mostrador (stock.py); el stock nunca queda negativo.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from ..tenant import PorEmpresa, PorSucursal, empresa_actual_id, sucursal_actual_id

CANTIDAD = dict(max_digits=12, decimal_places=3)
CERO = Decimal('0')


class Insumo(models.Model):
    class Unidad(models.TextChoices):
        KG = 'kg', 'Kilos (kg)'
        G = 'g', 'Gramos (g)'
        L = 'l', 'Litros (l)'
        ML = 'ml', 'Mililitros (ml)'
        U = 'u', 'Unidades (u)'

    empresa = models.ForeignKey('Empresa', on_delete=models.PROTECT, default=empresa_actual_id, editable=False, related_name='+')
    nombre = models.CharField(max_length=100)
    unidad = models.CharField(max_length=3, choices=Unidad.choices, default=Unidad.KG)
    costo = models.DecimalField('Costo por unidad', max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)],
                                help_text='Se actualiza con cada compra.')
    activo = models.BooleanField(default=True)

    objects = PorEmpresa()

    class Meta:
        app_label = 'restaurante'
        ordering = ['nombre']
        constraints = [models.UniqueConstraint(fields=['empresa', 'nombre'], name='insumo_unico_por_empresa')]

    def __str__(self):
        return f'{self.nombre} ({self.unidad})'


class PorPlato(PorSucursal):
    ruta = 'plato__categoria__empresa_id'
    por_empresa = True


class RecetaLinea(models.Model):
    plato = models.ForeignKey('Plato', on_delete=models.CASCADE, related_name='receta')
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name='recetas')
    cantidad = models.DecimalField(**CANTIDAD, validators=[MinValueValidator(Decimal('0.001'))],
                                   help_text='En la unidad del insumo (ej. 0,150 kg de carne).')

    objects = PorPlato()

    class Meta:
        app_label = 'restaurante'
        ordering = ['insumo__nombre']
        constraints = [models.UniqueConstraint(fields=['plato', 'insumo'], name='insumo_una_vez_por_receta')]

    def __str__(self):
        return f'{self.cantidad} {self.insumo.unidad} de {self.insumo.nombre}'

    @property
    def costo(self):
        return (self.cantidad * self.insumo.costo).quantize(Decimal('0.01'))


class Existencia(models.Model):
    sucursal = models.ForeignKey('Sucursal', on_delete=models.CASCADE, default=sucursal_actual_id, editable=False, related_name='+')
    insumo = models.ForeignKey(Insumo, on_delete=models.CASCADE, related_name='existencias')
    cantidad = models.DecimalField(**CANTIDAD, default=0)
    minimo = models.DecimalField('Stock mínimo (alerta)', **CANTIDAD, default=0, validators=[MinValueValidator(0)])

    objects = PorSucursal()

    class Meta:
        app_label = 'restaurante'
        constraints = [
            models.UniqueConstraint(fields=['sucursal', 'insumo'], name='existencia_unica'),
            models.CheckConstraint(condition=models.Q(cantidad__gte=0), name='stock_no_negativo'),
        ]

    @property
    def estado(self):
        if self.cantidad <= 0:
            return 'agotado'
        return 'bajo' if self.cantidad <= self.minimo else 'ok'


class Movimiento(models.Model):
    class Tipo(models.TextChoices):
        COMPRA = 'compra', 'Compra / entrada'
        VENTA = 'venta', 'Venta'
        AJUSTE = 'ajuste', 'Ajuste por conteo'
        MERMA = 'merma', 'Merma / pérdida'

    sucursal = models.ForeignKey('Sucursal', on_delete=models.CASCADE, default=sucursal_actual_id, editable=False, related_name='+')
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name='movimientos')
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    cantidad = models.DecimalField(**CANTIDAD, help_text='Positiva entra, negativa sale.')
    saldo = models.DecimalField(**CANTIDAD, help_text='Stock después del movimiento.')
    costo_unitario = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    nota = models.CharField(max_length=150, blank=True)
    pago = models.ForeignKey('Pago', on_delete=models.SET_NULL, null=True, blank=True, related_name='consumos')
    pedido = models.ForeignKey('Pedido', on_delete=models.SET_NULL, null=True, blank=True, related_name='consumos')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    creado = models.DateTimeField(default=timezone.now)

    objects = PorSucursal()

    class Meta:
        app_label = 'restaurante'
        ordering = ['-creado', '-pk']

    def __str__(self):
        return f'{self.get_tipo_display()} {self.cantidad} {self.insumo}'
