"""Movimientos de stock: compras, ajustes, mermas y el descuento automático de las ventas según las recetas."""
from collections import defaultdict

from django.db import IntegrityError, transaction

from . import tenant
from .models import Existencia, Insumo, Movimiento, RecetaLinea

Tipo = Movimiento.Tipo


def existencia(insumo):
    """La fila de stock de la sucursal activa para ese insumo, bloqueada para actualizarla (se crea en 0)."""
    try:
        with transaction.atomic():
            return Existencia.objects.select_for_update().get_or_create(insumo=insumo)[0]
    except IntegrityError:  # otra operación la creó al mismo tiempo
        return Existencia.objects.select_for_update().get(insumo=insumo)


def mover(insumo, cantidad, tipo, usuario=None, costo_unitario=None, nota='', pago=None):
    """Suma `cantidad` (negativa = sale) al stock de la sucursal activa y lo anota en el kárdex."""
    with transaction.atomic():
        ex = existencia(insumo)
        ex.cantidad += cantidad
        ex.save(update_fields=['cantidad'])
        if tipo == Tipo.COMPRA and costo_unitario is not None:
            Insumo.objects.filter(pk=insumo.pk).update(costo=costo_unitario)
        return Movimiento.objects.create(insumo=insumo, tipo=tipo, cantidad=cantidad, saldo=ex.cantidad,
                                         costo_unitario=costo_unitario, nota=nota[:150], pago=pago, usuario=usuario)


def ajustar(insumo, contado, usuario=None, nota=''):
    """Conteo físico: deja el stock en lo contado (el movimiento es la diferencia)."""
    with transaction.atomic():
        diferencia = contado - existencia(insumo).cantidad
        if diferencia:
            return mover(insumo, diferencia, Tipo.AJUSTE, usuario=usuario, nota=nota or 'Conteo físico')
    return None


def usa_inventario():
    s = tenant.actual()
    return bool(s and s.plan.inventario)


def descontar_venta(pago):
    """Descuenta los insumos de los platos cobrados en este pago, según sus recetas (si el plan tiene inventario)."""
    if not usa_inventario():
        return
    items = list(pago.items.values_list('plato_id', 'cantidad'))
    vendidos = defaultdict(int)
    for plato_id, cantidad in items:
        vendidos[plato_id] += cantidad
    consumo = defaultdict(int)
    insumos = {}
    for linea in RecetaLinea.objects.filter(plato_id__in=vendidos).select_related('insumo'):
        consumo[linea.insumo_id] += linea.cantidad * vendidos[linea.plato_id]
        insumos[linea.insumo_id] = linea.insumo
    for insumo_id, total in sorted(consumo.items()):  # orden fijo: evita bloqueos cruzados entre dos cobros
        mover(insumos[insumo_id], -total, Tipo.VENTA, usuario=pago.cobrado_por, nota=f'Recibo #{pago.pk}', pago=pago)
