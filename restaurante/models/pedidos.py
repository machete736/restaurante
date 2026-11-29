"""Pedidos (mesa, para llevar, delivery), sus platos y sus pagos."""
import re
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from ..tenant import PorPedido, PorSucursal, sucursal_actual_id

from .carta import Plato
from .mesas import Mesa
from .validadores import solo_letras, solo_telefono


class MetodoPago(models.TextChoices):
    EFECTIVO = 'efectivo', 'Efectivo'
    QR = 'qr', 'QR'
    TARJETA = 'tarjeta', 'Tarjeta'


class Pedido(models.Model):
    """Una cuenta. En mesa sigue abierta mientras haya gente; se puede pagar por partes."""

    sucursal = models.ForeignKey('Sucursal', on_delete=models.PROTECT, default=sucursal_actual_id, editable=False, related_name='+')
    objects = PorSucursal()

    class Estado(models.TextChoices):
        ABIERTO = 'abierto', 'Abierto'
        PAGADO = 'pagado', 'Cerrado'
        CANCELADO = 'cancelado', 'Anulado'

    class Tipo(models.TextChoices):
        MESA = 'mesa', 'Mesa'
        LLEVAR = 'llevar', 'Para llevar'
        DELIVERY = 'delivery', 'Delivery'
        MOSTRADOR = 'mostrador', 'Venta rápida'

    MetodoPago = MetodoPago

    tipo = models.CharField(max_length=10, choices=Tipo.choices, default=Tipo.MESA)
    mesa = models.ForeignKey(Mesa, on_delete=models.PROTECT, null=True, blank=True, related_name='pedidos')
    cliente = models.CharField(max_length=100, blank=True, validators=[solo_letras])
    telefono = models.CharField(max_length=20, blank=True, validators=[solo_telefono])
    direccion = models.CharField(max_length=200, blank=True)
    ubicacion = models.CharField(
        'Ubicación que mandó el cliente', max_length=500, blank=True,
        help_text='Enlace de Google Maps / WhatsApp o coordenadas "-16.5, -68.13".',
    )
    lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    hora_entrega = models.TimeField('Para qué hora', null=True, blank=True)
    repartidor = models.CharField(max_length=80, blank=True)
    repartidor_ref = models.ForeignKey('Repartidor', on_delete=models.PROTECT, null=True, blank=True, related_name='pedidos',
                                       verbose_name='repartidor de la lista')
    pago_repartidor = models.DecimalField('Pago al repartidor por el viaje', max_digits=8, decimal_places=2, default=0,
                                          validators=[MinValueValidator(0)])
    pago_repartidor_egreso = models.ForeignKey('Egreso', on_delete=models.SET_NULL, null=True, blank=True, related_name='viajes',
                                               help_text='Egreso con el que se le pagó este viaje.')
    en_camino_en = models.DateTimeField(null=True, blank=True)
    entregado_en = models.DateTimeField(null=True, blank=True)
    mesero = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='pedidos_atendidos',
    )
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.ABIERTO)
    costo_envio = models.DecimalField(max_digits=8, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    notas = models.TextField(blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)
    cerrado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = 'restaurante'
        ordering = ['-creado']
        constraints = [
            models.UniqueConstraint(
                fields=['mesa'],
                condition=models.Q(estado='abierto'),
                name='un_pedido_activo_por_mesa',
                violation_error_message='Esta mesa ya tiene un pedido activo.',
            ),
            models.CheckConstraint(
                condition=models.Q(tipo='mesa', mesa__isnull=False) | (~models.Q(tipo='mesa') & models.Q(mesa__isnull=True)),
                name='mesa_segun_tipo',
            ),
            models.CheckConstraint(
                condition=~models.Q(tipo='delivery') | ~models.Q(direccion=''),
                name='delivery_con_direccion',
            ),
            models.CheckConstraint(
                condition=models.Q(costo_envio=0) | models.Q(tipo='delivery', costo_envio__gt=0),
                name='envio_solo_delivery',
            ),
        ]

    def __str__(self):
        return f'Pedido #{self.pk} - {self.destino}'

    def save(self, *args, **kwargs):
        self.lat, self.lng = coordenadas(self.ubicacion) or (None, None)
        super().save(*args, **kwargs)

    @property
    def etapa(self):
        """Etapa de un pedido para llevar / delivery (para el tablero de entregas)."""
        if self.entregado_en:
            return 'entregado'
        if self.en_camino_en:
            return 'en_camino'
        estados = {i.estado for i in self.items.all()} - {PedidoItem.Estado.PENDIENTE}
        if not estados:
            return 'nuevo'  # sin platos, o aún sin enviar a cocina
        if estados <= {PedidoItem.Estado.LISTO, PedidoItem.Estado.ENTREGADO}:
            return 'listo'
        return 'preparando'

    @property
    def enlace_ubicacion(self):
        """Primer enlace dentro de lo que pegó el cliente (WhatsApp suele agregar texto alrededor)."""
        m = re.search(r'https?://\S+', self.ubicacion or '')
        return m.group(0) if m else ''

    @property
    def destino(self):
        if self.mesa_id:
            return str(self.mesa)
        etiqueta = self.get_tipo_display()
        return f'{etiqueta} · {self.cliente}' if self.cliente else etiqueta

    @property
    def total(self):
        return total_de(self, self.items.all())

    @property
    def pagado(self):
        return sum((p.monto for p in self.pagos.all()), 0)

    @property
    def saldo(self):
        return self.total - self.pagado

    @property
    def envio_pendiente(self):
        return self.costo_envio - sum((p.costo_envio for p in self.pagos.all()), 0)


class Pago(models.Model):
    """Un cobro de caja. Un pedido puede tener varios: antes, durante y después de consumir."""

    Metodo = MetodoPago
    objects = PorPedido()

    pedido = models.ForeignKey(Pedido, on_delete=models.PROTECT, related_name='pagos')
    turno = models.ForeignKey('Turno', on_delete=models.PROTECT, null=True, blank=True, related_name='pagos')
    cobrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='cobros',
    )
    metodo = models.CharField(max_length=10, choices=MetodoPago.choices)
    monto = models.DecimalField(max_digits=8, decimal_places=2)
    costo_envio = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    recibido = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'restaurante'
        ordering = ['-creado']

    def __str__(self):
        return f'Pago #{self.pk} - Bs {self.monto}'

    @property
    def vuelto(self):
        return None if self.recibido is None else self.recibido - self.monto


class PedidoItem(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Sin enviar'
        EN_COCINA = 'en_cocina', 'En cocina'
        LISTO = 'listo', 'Listo para recoger'
        ENTREGADO = 'entregado', 'Entregado'

    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name='items')
    plato = models.ForeignKey(Plato, on_delete=models.PROTECT)
    cantidad = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1)])
    # Copia del precio al momento del pedido: cambiar la carta no altera pedidos hechos.
    precio_unitario = models.DecimalField(max_digits=8, decimal_places=2, editable=False)
    nota = models.CharField(max_length=200, blank=True)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE)
    enviado_en = models.DateTimeField(null=True, blank=True)
    para_llevar = models.BooleanField(default=False, help_text='Plato de una mesa que se lleva (va en el apartado "para llevar").')
    pago = models.ForeignKey(Pago, on_delete=models.PROTECT, null=True, blank=True, related_name='items')

    objects = PorPedido()

    class Meta:
        app_label = 'restaurante'
        ordering = ['pk']
        constraints = [
            models.CheckConstraint(condition=models.Q(cantidad__gte=1), name='cantidad_minima_1'),
        ]

    def __str__(self):
        return f'{self.cantidad} x {self.plato}'

    def save(self, *args, **kwargs):
        if self.precio_unitario is None:
            self.precio_unitario = self.plato.precio
        super().save(*args, **kwargs)

    @property
    def subtotal(self):
        return self.cantidad * self.precio_unitario


def coordenadas(texto):
    """Saca (lat, lng) de un enlace de Google Maps o de un texto "lat, lng". None si no hay."""
    m = re.search(r'(-?\d{1,2}\.\d{3,})\s*,\s*(-?\d{1,3}\.\d{3,})', texto or '')
    if not m:
        return None
    lat, lng = Decimal(m.group(1)).quantize(Decimal('0.000001')), Decimal(m.group(2)).quantize(Decimal('0.000001'))
    return (lat, lng) if abs(lat) <= 90 and abs(lng) <= 180 else None


def total_de(pedido, items):
    """Platos + envío. Recibe los ítems ya cargados para no repetir consultas."""
    return pedido.costo_envio + sum((i.subtotal for i in items), 0)
