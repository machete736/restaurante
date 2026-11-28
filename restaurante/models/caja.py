"""Caja: turnos de cajero (corte) y egresos."""
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from ..tenant import PorSucursal, sucursal_actual_id
from django.utils import timezone

from .pedidos import MetodoPago
from .validadores import reducir_imagen, validar_tamano


class Turno(models.Model):
    """Turno de la caja (hay una sola caja física): la abre un cajero y todo lo que se cobra o paga
    con su efectivo mientras está abierta entra en ese corte."""

    sucursal = models.ForeignKey('Sucursal', on_delete=models.PROTECT, default=sucursal_actual_id, editable=False, related_name='+')
    objects = PorSucursal()
    cajero = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='turnos')
    abierto_en = models.DateTimeField(auto_now_add=True)
    cerrado_en = models.DateTimeField(null=True, blank=True)
    monto_inicial = models.DecimalField(max_digits=8, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    monto_contado = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    notas = models.CharField(max_length=200, blank=True)

    class Meta:
        app_label = 'restaurante'
        ordering = ['-abierto_en']
        constraints = [
            # Una sola caja abierta a la vez por sucursal, para todos sus usuarios.
            models.UniqueConstraint(
                fields=['sucursal'], condition=models.Q(cerrado_en__isnull=True),
                name='una_caja_abierta', violation_error_message='Ya hay una caja abierta.',
            ),
        ]

    def __str__(self):
        return f'Turno #{self.pk} - {self.cajero}'

    @classmethod
    def abierta(cls):
        return cls.objects.filter(cerrado_en__isnull=True).select_related('cajero').first()

    def resumen(self):
        pagos = list(self.pagos.select_related('pedido__mesa', 'cobrado_por'))
        por_metodo = {m: 0 for m in MetodoPago.values}
        por_cajero = {}
        for p in pagos:
            por_metodo[p.metodo] += p.monto
            quien = p.cobrado_por or self.cajero
            nombre = quien.get_full_name() or quien.username
            por_cajero[nombre] = por_cajero.get(nombre, 0) + p.monto
        egresos = list(self.egresos.all())
        egresos_caja = sum((e.monto for e in egresos if e.de_caja), 0)
        total = sum(por_metodo.values())
        esperado = self.monto_inicial + por_metodo[MetodoPago.EFECTIVO] - egresos_caja
        return {
            'pagos': pagos,
            'n_pagos': len(pagos),
            'total': total,
            'por_metodo': [(MetodoPago(m).label, v) for m, v in por_metodo.items()],
            'por_cajero': sorted(por_cajero.items(), key=lambda x: -x[1]),
            'egresos': egresos,
            'egresos_caja': egresos_caja,
            'efectivo_esperado': esperado,
            'diferencia': None if self.monto_contado is None else self.monto_contado - esperado,
        }


class Egreso(models.Model):
    """Dinero que sale: sueldos, compras, servicios, alquiler..."""

    class Categoria(models.TextChoices):
        SUELDO = 'sueldo', 'Sueldo / pago a empleado'
        ADELANTO = 'adelanto', 'Adelanto de sueldo'
        INSUMOS = 'insumos', 'Compras de insumos'
        BEBIDAS = 'bebidas', 'Bebidas'
        GAS = 'gas', 'Gas'
        SERVICIOS = 'servicios', 'Servicios básicos (luz, agua, internet)'
        ALQUILER = 'alquiler', 'Alquiler'
        MANTENIMIENTO = 'mantenimiento', 'Mantenimiento / reparaciones'
        TRANSPORTE = 'transporte', 'Transporte'
        IMPUESTOS = 'impuestos', 'Impuestos'
        OTRO = 'otro', 'Otros'

    CON_EMPLEADO = [Categoria.SUELDO, Categoria.ADELANTO]

    class Metodo(models.TextChoices):
        CAJA = 'caja', 'Efectivo de la caja'
        EFECTIVO = 'efectivo', 'Efectivo (fuera de caja)'
        QR = 'qr', 'QR'
        TRANSFERENCIA = 'transferencia', 'Transferencia'
        TARJETA = 'tarjeta', 'Tarjeta'

    fecha = models.DateField(default=timezone.localdate)
    categoria = models.CharField(max_length=15, choices=Categoria.choices)
    descripcion = models.CharField(max_length=200)
    monto = models.DecimalField(max_digits=8, decimal_places=2, validators=[MinValueValidator(0.01)])
    metodo = models.CharField('Cómo se pagó', max_length=15, choices=Metodo.choices, default=Metodo.CAJA)
    empleado = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='pagos_recibidos',
    )
    proveedor = models.CharField('Proveedor / a quién se pagó', max_length=100, blank=True)
    comprobante = models.CharField('N° de factura o recibo', max_length=40, blank=True)
    foto = models.ImageField('Foto del comprobante', upload_to='egresos/', blank=True, validators=[validar_tamano])
    turno = models.ForeignKey(Turno, on_delete=models.PROTECT, null=True, blank=True, related_name='egresos')
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='egresos_registrados')
    sucursal = models.ForeignKey('Sucursal', on_delete=models.PROTECT, default=sucursal_actual_id, editable=False, related_name='+')

    objects = PorSucursal()
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'restaurante'
        ordering = ['-fecha', '-creado']
        constraints = [
            models.CheckConstraint(condition=models.Q(monto__gt=0), name='egreso_monto_positivo'),
        ]

    def __str__(self):
        return f'{self.get_categoria_display()} - {self.monto}'

    def save(self, *args, **kwargs):
        if self.foto and not self.foto._committed:
            self.foto = reducir_imagen(self.foto, lado=1400)
        super().save(*args, **kwargs)

    @property
    def de_caja(self):
        return self.metodo == self.Metodo.CAJA
