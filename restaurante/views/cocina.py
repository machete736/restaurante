"""Pantalla de cocina: comandas pendientes, aviso con sonido y "listo"."""
from django.db.models import Max, Min, Prefetch
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..models import Pedido, PedidoItem
from .comun import ANULADO, COCINA, Item, requiere, rol

EN_COCINA = PedidoItem.objects.filter(estado=Item.EN_COCINA).exclude(pedido__estado=ANULADO)


def ultima_llegada():
    """Marca de tiempo del último plato enviado a cocina (para detectar pedidos nuevos)."""
    ultimo = EN_COCINA.aggregate(m=Max('enviado_en'))['m']
    return ultimo.timestamp() if ultimo else 0


@rol(COCINA)
@requiere('mesas')
def cocina(request):
    pedidos = list(
        Pedido.objects.exclude(estado=ANULADO).filter(items__estado=Item.EN_COCINA)
        .annotate(desde=Min('items__enviado_en'))
        .order_by('desde')
        .select_related('mesa')
        .prefetch_related(Prefetch(
            'items',
            queryset=PedidoItem.objects.filter(estado=Item.EN_COCINA).select_related('plato'),
            to_attr='en_cocina',
        ))
    )
    ahora = timezone.now()
    for p in pedidos:
        p.minutos = int((ahora - p.desde).total_seconds() // 60) if p.desde else 0
    plantilla = 'restaurante/cocina/_comandas.html' if request.GET.get('parcial') else 'restaurante/cocina/cocina.html'
    return render(request, plantilla, {'pedidos': pedidos, 'marca': ultima_llegada()})


@rol(COCINA)
@requiere('mesas')
def estado(request):
    return JsonResponse({'marca': ultima_llegada(), 'pendientes': EN_COCINA.count()})


@rol(COCINA)
@require_POST
@requiere('mesas')
def marcar_listo(request, pk):
    # Solo los ítems que cocina tenía en pantalla: lo que llegó después sigue pendiente.
    ids = [int(i) for i in request.POST.getlist('items') if i.isdigit()]
    PedidoItem.objects.filter(pk__in=ids, pedido_id=pk, estado=Item.EN_COCINA).update(estado=Item.LISTO)
    if request.headers.get('X-Requested-With') == 'fetch':
        return HttpResponse(status=204)
    return redirect('cocina')
