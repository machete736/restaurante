"""Toma de pedidos: crear, agregar platos, enviar a cocina, entregar, liberar mesa."""
from collections import Counter

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import F, Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..forms import AgregarItemForm, NuevoPedidoForm
from ..models import Categoria, Configuracion, Mesa, Pedido, PedidoItem, Plato
from ..stock import StockInsuficiente, descontar, faltantes, platos_sin_stock
from .comun import ABIERTO, ANULADO, CAJA, CERRADO, COCINA, MESERO, Item, requiere, rol

MAX_CANTIDAD = 99


@rol(MESERO, CAJA)
@requiere('mesas')
def nuevo(request):
    form = NuevoPedidoForm(request.POST or None, initial={'tipo': request.GET.get('tipo', Pedido.Tipo.LLEVAR)})
    if request.method == 'POST' and form.is_valid():
        pedido = form.save(commit=False)
        pedido.mesero = request.user
        pedido.save()
        return redirect('pedido', pedido.pk)
    return render(request, 'restaurante/pedidos/nuevo.html', {'form': form})


@rol(MESERO, CAJA)
def detalle(request, pk):
    pedido = get_object_or_404(
        Pedido.objects.select_related('mesa', 'mesero').prefetch_related('pagos'), pk=pk,
    )
    items = list(pedido.items.select_related('plato'))
    categorias = list(Categoria.objects.prefetch_related(
        Prefetch('platos', queryset=Plato.objects.filter(disponible=True), to_attr='disponibles')
    ))
    en_pedido = Counter()
    for i in items:
        en_pedido[i.plato_id] += i.cantidad
    sin_stock = platos_sin_stock()
    for c in categorias:
        for p in c.disponibles:
            p.en_pedido = en_pedido[p.pk]
            p.sin_stock = p.pk in sin_stock
    total = pedido.costo_envio + sum((i.subtotal for i in items), 0)
    pagado = pedido.pagado
    if pedido.tipo == Pedido.Tipo.DELIVERY:
        from .entregas import enlace_repartidor, lista_repartidores
        pedido.wa_repartidor = enlace_repartidor(pedido)
        repartidores = lista_repartidores()
    else:
        repartidores = []
    return render(request, 'restaurante/pedidos/detalle.html', {
        'pedido': pedido, 'repartidores': repartidores,
        'abierto': pedido.estado == ABIERTO,
        'items': items,
        'items_servir': [i for i in items if not i.para_llevar],
        'items_llevar': [i for i in items if i.para_llevar],
        'total': total,
        'pagado': pagado,
        'saldo': total - pagado,
        'categorias': [c for c in categorias if c.disponibles],
        'hay_pendientes': any(i.estado == Item.PENDIENTE for i in items),
        'hay_listos': any(i.estado == Item.LISTO for i in items),
        'n_platos': sum(en_pedido.values()),
        'mapa': (f'{pedido.lat},{pedido.lng}' if pedido.lat is not None
                 else f'{pedido.direccion}, {Configuracion.actual().ciudad}' if pedido.direccion else ''),
        'mesas_libres': (Mesa.objects.filter(activa=True).exclude(pedidos__estado=ABIERTO)
                         if pedido.tipo == Pedido.Tipo.MESA and pedido.estado == ABIERTO else []),
    })


@rol(MESERO, CAJA)
@require_POST
def agregar_item(request, pk):
    pedido = get_object_or_404(Pedido, pk=pk, estado=ABIERTO)
    form = AgregarItemForm(request.POST)
    if not form.is_valid():
        messages.error(request, 'No se pudo agregar: revisa la cantidad (1-99) o si el plato sigue disponible.')
        return redirect('pedido', pk)
    nuevo = form.save(commit=False)
    ya = sum(pedido.items.filter(plato=nuevo.plato, estado=Item.PENDIENTE).values_list('cantidad', flat=True))
    if falta := faltantes([(nuevo.plato_id, ya + nuevo.cantidad, nuevo.para_llevar or pedido.tipo != Pedido.Tipo.MESA)]):
        messages.error(request, f'No alcanza el stock para {nuevo.plato.nombre}: falta {", ".join(falta)}.')
        return redirect('pedido', pk)
    # Mismo plato, misma nota, mismo apartado y aún sin enviar ni pagar: se suma a la fila (1x -> 2x).
    igual = pedido.items.filter(
        plato=nuevo.plato, nota=nuevo.nota, para_llevar=nuevo.para_llevar, precio_unitario=nuevo.plato.precio,
        estado=Item.PENDIENTE, pago__isnull=True,
    ).first()
    if igual and igual.cantidad + nuevo.cantidad <= MAX_CANTIDAD:
        PedidoItem.objects.filter(pk=igual.pk).update(cantidad=F('cantidad') + nuevo.cantidad)
        igual.refresh_from_db()
        messages.success(request, f'Ahora: {igual}')
    else:
        nuevo.pedido = pedido
        nuevo.save()
        messages.success(request, f'Agregado: {nuevo}')
    return redirect('pedido', pk)


@rol(MESERO, CAJA)
@require_POST
def cambiar_cantidad(request, pk):
    """Botones − / + de una fila aún sin enviar ni pagar. En 0 se quita."""
    item = get_object_or_404(PedidoItem, pk=pk, estado=Item.PENDIENTE, pago__isnull=True, pedido__estado=ABIERTO)
    delta = 1 if request.POST.get('delta') == '1' else -1
    if item.cantidad + delta <= 0:
        item.delete()
    elif item.cantidad + delta <= MAX_CANTIDAD:
        PedidoItem.objects.filter(pk=pk).update(cantidad=F('cantidad') + delta)
    return redirect('pedido', item.pedido_id)


@rol(MESERO, CAJA)
@require_POST
def enviar_a_cocina(request, pk):
    pedido = get_object_or_404(Pedido, pk=pk, estado=ABIERTO)
    try:
        with transaction.atomic():
            pendientes = pedido.items.filter(estado=Item.PENDIENTE)
            ids = list(pendientes.values_list('pk', flat=True))
            sin_mesa = pedido.tipo != Pedido.Tipo.MESA
            descontar([(p, c, ll or sin_mesa) for p, c, ll in pendientes.values_list('plato_id', 'cantidad', 'para_llevar')],
                      f'Pedido #{pedido.pk}', request.user, pedido=pedido)
            n = pendientes.filter(pk__in=ids).update(estado=Item.EN_COCINA, enviado_en=timezone.now())
    except StockInsuficiente as e:
        messages.error(request, f'{e} No se envió nada a cocina: quita o cambia esos platos.')
        return redirect('pedido', pk)
    messages.success(request, f'{n} plato(s) enviados a cocina.')
    if n and Configuracion.actual().imprime_comanda:
        return redirect(f"{reverse('comanda', args=[pk])}?items={','.join(map(str, ids))}&imprimir=1")
    return redirect('mesas')


@rol(MESERO, CAJA, COCINA)
def comanda(request, pk):
    """Ticket para cocina (sin precios). Con ?items=1,2 solo esos platos (lo recién enviado)."""
    pedido = get_object_or_404(Pedido.objects.select_related('mesa', 'mesero'), pk=pk)
    items = pedido.items.select_related('plato').exclude(estado=Item.PENDIENTE)
    ids = [int(i) for i in request.GET.get('items', '').split(',') if i.isdigit()]
    if ids:
        items = items.filter(pk__in=ids)
    items = list(items)
    return render(request, 'restaurante/pedidos/comanda.html', {
        'pedido': pedido,
        'items_servir': [i for i in items if not i.para_llevar],
        'items_llevar': [i for i in items if i.para_llevar],
        'imprimir': 'imprimir' in request.GET,
    })


@rol(MESERO, CAJA)
@require_POST
@requiere('mesas')
def mover_mesa(request, pk):
    """Los clientes se cambian de mesa: el pedido (platos y pagos) pasa a la nueva."""
    pedido = get_object_or_404(Pedido.objects.select_related('mesa'), pk=pk, estado=ABIERTO, tipo=Pedido.Tipo.MESA)
    mesa_id = request.POST.get('mesa', '')
    destino = get_object_or_404(Mesa, pk=int(mesa_id) if mesa_id.isdigit() else 0, activa=True)
    anterior = pedido.mesa
    try:
        with transaction.atomic():
            Pedido.objects.filter(pk=pk).update(mesa=destino, actualizado=timezone.now())
    except IntegrityError:
        messages.error(request, f'La {destino} ya está ocupada. Elige una mesa libre.')
        return redirect('pedido', pk)
    messages.success(request, f'Pedido movido de la {anterior} a la {destino}.')
    return redirect('pedido', pk)


@rol(MESERO, CAJA)
@require_POST
def marcar_entregado(request, pk):
    # También para pedidos ya cerrados (para llevar / delivery se cobran antes).
    pedido = get_object_or_404(Pedido.objects.exclude(estado=ANULADO), pk=pk)
    pedido.items.filter(estado=Item.LISTO).update(estado=Item.ENTREGADO)
    return redirect('pedido', pk)


@rol(MESERO, CAJA)
@require_POST
def liberar(request, pk):
    """Cierra la cuenta cuando los clientes se van. Solo si no queda nada por cobrar."""
    pedido = get_object_or_404(Pedido.objects.prefetch_related('items', 'pagos'), pk=pk, estado=ABIERTO)
    if pedido.saldo > 0:
        messages.error(request, f'No se puede liberar: falta cobrar Bs {pedido.saldo:.2f}.')
        return redirect('pedido', pk)
    if not pedido.pagos.exists():
        messages.error(request, 'Este pedido no tiene cobros. Si fue un error, anúlalo desde Caja.')
        return redirect('pedido', pk)
    Pedido.objects.filter(pk=pk, estado=ABIERTO).update(estado=CERRADO, cerrado_en=timezone.now())
    messages.success(request, f'{pedido.destino} liberada.')
    return redirect('mesas')
