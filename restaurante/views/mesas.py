"""Salón (mesas para el mesero) y gestión de mesas (administrador)."""
from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..forms import MesaForm
from ..models import Mesa, Pago, Pedido
from .comun import ABIERTO, CAJA, CERRADO, MESERO, Item, guardar, requiere, rol, solo_admin
from .reservas import proximas_por_mesa


def con_conteos(pedidos):
    return pedidos.annotate(
        n_items=Count('items', distinct=True),
        n_listos=Count('items', filter=Q(items__estado=Item.LISTO), distinct=True),
    )


@rol(MESERO, CAJA)
@requiere('mesas')
def salon(request):
    abiertos = con_conteos(Pedido.objects.filter(estado=ABIERTO, tipo=Pedido.Tipo.MESA)).prefetch_related(
        'items', Prefetch('pagos', queryset=Pago.objects.only('pedido_id', 'monto')),
    )
    por_mesa = {p.mesa_id: p for p in abiertos}
    lista = [(m, por_mesa.get(m.pk)) for m in Mesa.objects.filter(activa=True)]
    # Sin mesa abiertos, o ya cerrados (cobro adelantado) con platos aún por entregar.
    ids = Pedido.objects.filter(
        Q(estado=ABIERTO, mesa__isnull=True)
        | Q(estado=CERRADO, entregado_en__isnull=True, cerrado_en__date=timezone.localdate(),
            items__estado__in=[Item.EN_COCINA, Item.LISTO])
    ).exclude(entregado_en__isnull=False).values('pk')
    otros = con_conteos(Pedido.objects.filter(pk__in=ids)).order_by('creado')
    proximas = proximas_por_mesa()
    for m, _ in lista:
        m.reserva = proximas.get(m.pk)
    return render(request, 'restaurante/mesas/salon.html', {'mesas': lista, 'otros': otros})


@rol(MESERO, CAJA)
@require_POST
@requiere('mesas')
def abrir_pedido(request, mesa_id):
    mesa = get_object_or_404(Mesa, pk=mesa_id, activa=True)
    # get_or_create + la restricción única evitan dos pedidos si dos meseros tocan a la vez.
    pedido, _ = Pedido.objects.get_or_create(mesa=mesa, estado=ABIERTO, defaults={'mesero': request.user})
    return redirect('pedido', pedido.pk)


@solo_admin
@requiere('mesas')
def gestion(request):
    return render(request, 'restaurante/mesas/gestion.html', {'mesas': Mesa.objects.all()})


@solo_admin
@requiere('mesas')
def formulario(request, pk=None):
    m = get_object_or_404(Mesa, pk=pk) if pk else None
    form = MesaForm(request.POST or None, instance=m)
    return guardar(request, form, 'restaurante/mesas/form.html', 'mesas_gestion', '{obj} guardada.', {'obj': m})
