"""Movimientos de stock: compras, ajustes, mermas y el descuento de lo que se prepara o se vende.

El stock nunca queda negativo: si falta un insumo, el plato no sale a cocina ni se vende (StockInsuficiente).
Se descuenta cuando el plato sale a cocina (mesa, para llevar, delivery) o al vender en mostrador.
"""
from collections import defaultdict
from decimal import Decimal

from django.db import IntegrityError, transaction

from . import tenant
from .models import Existencia, Insumo, Movimiento, RecetaLinea

Tipo = Movimiento.Tipo


class StockInsuficiente(Exception):
    """Falta stock de algún insumo (el mensaje dice cuál y cuánto)."""


def usa_inventario():
    s = tenant.actual()
    return bool(s and s.plan.inventario)


def existencia(insumo):
    """La fila de stock de la sucursal activa para ese insumo, bloqueada para actualizarla (se crea en 0)."""
    try:
        with transaction.atomic():
            return Existencia.objects.select_for_update().get_or_create(insumo=insumo)[0]
    except IntegrityError:  # otra operación la creó al mismo tiempo
        return Existencia.objects.select_for_update().get(insumo=insumo)


def fmt(n):
    return f'{n.normalize():f}'.replace('.', ',') if isinstance(n, Decimal) else str(n)


def mover(insumo, cantidad, tipo, usuario=None, costo_unitario=None, nota='', pago=None, pedido=None, proveedor=None):
    """Suma `cantidad` (negativa = sale) al stock de la sucursal activa y lo anota en el kárdex."""
    with transaction.atomic():
        ex = existencia(insumo)
        if ex.cantidad + cantidad < 0:
            raise StockInsuficiente(f'No hay stock suficiente de {insumo.nombre}: hay {fmt(ex.cantidad)} {insumo.unidad}.')
        ex.cantidad += cantidad
        ex.save(update_fields=['cantidad'])
        if tipo == Tipo.COMPRA and costo_unitario is not None:
            Insumo.objects.filter(pk=insumo.pk).update(costo=costo_unitario)
        return Movimiento.objects.create(insumo=insumo, tipo=tipo, cantidad=cantidad, saldo=ex.cantidad, costo_unitario=costo_unitario,
                                         nota=nota[:150], pago=pago, pedido=pedido, usuario=usuario,
                                         proveedor=proveedor)


def ajustar(insumo, contado, usuario=None, nota=''):
    """Conteo físico: deja el stock en lo contado (el movimiento es la diferencia)."""
    with transaction.atomic():
        diferencia = contado - existencia(insumo).cantidad
        if diferencia:
            return mover(insumo, diferencia, Tipo.AJUSTE, usuario=usuario, nota=nota or 'Conteo físico')
    return None


def consumo(lineas):
    """[(plato_id, cantidad[, para_llevar])] -> {insumo: cantidad total} según las recetas.

    Lo marcado "solo para llevar" en la receta (táper, bolsa) se cuenta solo en las líneas para llevar.
    """
    vendidos, llevar = defaultdict(int), defaultdict(int)
    for plato_id, cantidad, *resto in lineas:
        vendidos[plato_id] += cantidad
        if resto and resto[0]:
            llevar[plato_id] += cantidad
    total, insumos = defaultdict(int), {}
    for linea in RecetaLinea.objects.filter(plato_id__in=vendidos).select_related('insumo'):
        n = llevar[linea.plato_id] if linea.solo_llevar else vendidos[linea.plato_id]
        if n:
            total[linea.insumo_id] += linea.cantidad * n
            insumos[linea.insumo_id] = linea.insumo
    return {insumos[i]: c for i, c in sorted(total.items())}  # orden fijo: evita bloqueos cruzados


def faltantes(lineas):
    """Aviso previo (sin bloquear): qué insumos no alcanzan para estas líneas."""
    if not usa_inventario():
        return []
    necesita = consumo(lineas)
    hay = {e.insumo_id: e.cantidad for e in Existencia.objects.filter(insumo__in=necesita)}
    return [f'{i.nombre} (hay {fmt(hay.get(i.pk, Decimal(0)))} {i.unidad}, se necesitan {fmt(c)})'
            for i, c in necesita.items() if hay.get(i.pk, 0) < c]


def descontar(lineas, nota, usuario=None, pago=None, pedido=None):
    """Descuenta los insumos de estas líneas (todo o nada). StockInsuficiente si algo no alcanza."""
    if not usa_inventario():
        return
    necesita = consumo(lineas)
    with transaction.atomic():
        filas = {i: existencia(i) for i in necesita}  # bloquea todas antes de revisar
        faltan = [f'{i.nombre} (hay {fmt(filas[i].cantidad)} {i.unidad}, se necesitan {fmt(c)})'
                  for i, c in necesita.items() if filas[i].cantidad < c]
        if faltan:
            raise StockInsuficiente('No hay stock suficiente: ' + '; '.join(faltan) + '.')
        for insumo, c in necesita.items():
            mover(insumo, -c, Tipo.VENTA, usuario=usuario, nota=nota, pago=pago, pedido=pedido)


def platos_sin_stock():
    """Ids de platos que hoy no alcanzan para 1 unidad (para marcarlos en las pantallas de venta)."""
    if not usa_inventario():
        return set()
    hay = {e.insumo_id: e.cantidad for e in Existencia.objects.all()}
    return {r.plato_id for r in RecetaLinea.objects.filter(solo_llevar=False) if hay.get(r.insumo_id, 0) < r.cantidad}
