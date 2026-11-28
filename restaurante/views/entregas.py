"""Tablero de delivery y para llevar: nuevo → preparando → listo → en camino → entregado."""
from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..models import Pedido
from .comun import ANULADO, CAJA, MESERO, Item, requiere, rol

COLUMNAS = [
    ('nuevo', 'Nuevos', 'bi-inbox'),
    ('preparando', 'En preparación', 'bi-fire'),
    ('listo', 'Listos', 'bi-bell'),
    ('en_camino', 'En camino', 'bi-scooter'),
    ('entregado', 'Entregados hoy', 'bi-check2-all'),
]


@rol(MESERO, CAJA)
@requiere('mesas')
def tablero(request):
    hoy = timezone.localdate()
    pedidos = (
        Pedido.objects.filter(tipo__in=[Pedido.Tipo.LLEVAR, Pedido.Tipo.DELIVERY]).exclude(estado=ANULADO)
        .filter(Q(entregado_en__isnull=True) | Q(entregado_en__date=hoy))
        .select_related('mesero').prefetch_related('items__plato', 'pagos')
        .order_by('hora_entrega', 'creado')
    )
    columnas = {clave: [] for clave, _, _ in COLUMNAS}
    for p in pedidos:
        columnas[p.etapa].append(p)
    return render(request, 'restaurante/entregas/tablero.html', {
        'columnas': [(clave, nombre, icono, columnas[clave]) for clave, nombre, icono in COLUMNAS],
        'firma': ';'.join(f'{p.pk}:{p.etapa}' for p in pedidos),
        'n_listos': len(columnas['listo']),
    })


@rol(MESERO, CAJA)
@require_POST
@requiere('mesas')
def salir(request, pk):
    pedido = get_object_or_404(Pedido, pk=pk, tipo=Pedido.Tipo.DELIVERY, entregado_en__isnull=True)
    pedido.repartidor = request.POST.get('repartidor', '').strip()[:80]
    pedido.en_camino_en = timezone.now()
    pedido.save(update_fields=['repartidor', 'en_camino_en', 'actualizado'])
    pedido.items.filter(estado=Item.LISTO).update(estado=Item.ENTREGADO)
    messages.success(request, f'{pedido.destino}: salió a entregar{" con " + pedido.repartidor if pedido.repartidor else ""}.')
    return redirect(request.POST.get('volver') or 'entregas')


@rol(MESERO, CAJA)
@require_POST
@requiere('mesas')
def entregar(request, pk):
    pedido = get_object_or_404(Pedido.objects.prefetch_related('items', 'pagos'), pk=pk, entregado_en__isnull=True)
    pedido.entregado_en = timezone.now()
    pedido.save(update_fields=['entregado_en', 'actualizado'])
    pedido.items.exclude(estado=Item.PENDIENTE).update(estado=Item.ENTREGADO)
    if pedido.saldo > 0:
        messages.warning(request, f'{pedido.destino} entregado. Falta cobrar {pedido.saldo:.2f}.')
    else:
        messages.success(request, f'{pedido.destino} entregado.')
    return redirect(request.POST.get('volver') or 'entregas')
