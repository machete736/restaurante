"""Registrar cobros: lo usan la caja, la venta rápida y la confirmación de pagos QR (mismo código para los tres)."""
from django.db import transaction
from django.utils import timezone

from .models import Pago, Pedido, PedidoItem, Plato
from .stock import StockInsuficiente, descontar

Item = PedidoItem.Estado


class CobroError(Exception):
    """El cobro no se pudo hacer (el mensaje es para mostrar a la cajera)."""


def total_pedido(pedido, item_ids, costo_envio):
    platos = sum((i.subtotal for i in pedido.items.filter(pago__isnull=True, pk__in=item_ids)), 0)
    return platos + (costo_envio if pedido.tipo == Pedido.Tipo.DELIVERY else 0)


def cobrar_pedido(pedido_pk, item_ids, metodo, costo_envio, recibido, liberar, usuario, turno, total_esperado=None):
    """Cobra esos platos (aún sin pagar) del pedido. Devuelve el Pago. Seguro ante dos cobros a la vez."""
    ahora = timezone.now()
    with transaction.atomic():
        pedido = Pedido.objects.select_for_update().filter(pk=pedido_pk).first()
        if pedido is None or pedido.estado != Pedido.Estado.ABIERTO:
            raise CobroError('Este pedido ya fue cerrado o anulado.')
        pendientes = list(pedido.items.filter(pago__isnull=True, pk__in=item_ids))
        if not pendientes:
            raise CobroError('No hay platos por cobrar en este pedido.')
        es_delivery = pedido.tipo == Pedido.Tipo.DELIVERY
        costo_envio = costo_envio if es_delivery else 0
        total = sum((i.subtotal for i in pendientes), 0) + costo_envio
        if total_esperado is not None and total != total_esperado:
            raise CobroError('El pedido cambió mientras se esperaba el pago. Revisa y vuelve a cobrar.')
        if es_delivery:  # el envío que se cobra ahora reemplaza al pendiente
            pedido.costo_envio = pedido.costo_envio - pedido.envio_pendiente + costo_envio
            pedido.save(update_fields=['costo_envio', 'actualizado'])
        pago = Pago.objects.create(pedido=pedido, turno=turno, metodo=metodo, monto=total, costo_envio=costo_envio,
                                   recibido=recibido, cobrado_por=usuario)
        # update condicionado: un plato no se cobra dos veces aunque dos cajeros cobren a la vez.
        if pedido.items.filter(pk__in=[i.pk for i in pendientes], pago__isnull=True).update(pago=pago) != len(pendientes):
            raise CobroError('Otro cobro se hizo al mismo tiempo. Revisa el pedido y vuelve a cobrar.')
        # Lo pagado y aún no enviado pasa a cocina (y descuenta sus insumos).
        a_cocina = pedido.items.filter(pago=pago, estado=Item.PENDIENTE)
        try:
            sin_mesa = pedido.tipo != Pedido.Tipo.MESA
            descontar([(p, c, ll or sin_mesa) for p, c, ll in a_cocina.values_list('plato_id', 'cantidad', 'para_llevar')],
                      f'Pedido #{pedido.pk}', usuario, pago=pago, pedido=pedido)
        except StockInsuficiente as e:
            raise CobroError(str(e)) from e
        a_cocina.update(estado=Item.EN_COCINA, enviado_en=ahora)
        sin_mesa = pedido.tipo != Pedido.Tipo.MESA
        if (sin_mesa or liberar) and not pedido.items.filter(pago__isnull=True).exists():
            Pedido.objects.filter(pk=pedido.pk).update(estado=Pedido.Estado.PAGADO, cerrado_en=ahora, actualizado=ahora)
    return pago


def vender(lineas, metodo, recibido, cliente, a_cocina, usuario, turno, llevar=False):
    """Venta rápida: lineas = [(plato_id, cantidad, precio)]. Crea el pedido ya cerrado con su cobro."""
    ahora = timezone.now()
    platos = Plato.objects.in_bulk([pid for pid, _, _ in lineas])
    lineas = [(platos[pid], cant, precio) for pid, cant, precio in lineas if pid in platos]
    if not lineas:
        raise CobroError('Agrega al menos un producto.')
    total = sum((precio * cant for _, cant, precio in lineas), 0)
    with transaction.atomic():
        pedido = Pedido.objects.create(tipo=Pedido.Tipo.MOSTRADOR, cliente=cliente[:100], mesero=usuario,
                                       estado=Pedido.Estado.PAGADO, cerrado_en=ahora)
        # Para llevar: los platos van marcados así (recibo y comanda) y gastan sus descartables.
        pago = Pago.objects.create(pedido=pedido, turno=turno, metodo=metodo, monto=total, recibido=recibido, cobrado_por=usuario)
        PedidoItem.objects.bulk_create([
            PedidoItem(pedido=pedido, plato=p, cantidad=c, precio_unitario=precio, pago=pago, para_llevar=llevar,
                       estado=Item.EN_COCINA if a_cocina else Item.ENTREGADO, enviado_en=ahora if a_cocina else None)
            for p, c, precio in lineas
        ])
        try:
            descontar([(p.pk, c, llevar) for p, c, _ in lineas], f'Venta rápida #{pedido.pk}', usuario, pago=pago, pedido=pedido)
        except StockInsuficiente as e:
            raise CobroError(str(e)) from e
    return pago
