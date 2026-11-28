"""Venta rápida (mostrador): la cajera toca los productos, cobra y sale el recibo, todo en una pantalla.

Crea un pedido tipo "Venta rápida" ya cerrado, con un solo cobro. Disponible en todos los planes.
"""
from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from ..forms import CobrarForm
from ..models import Categoria, Configuracion, Pago, Pedido, PedidoItem, Plato
from .comun import CAJA, CERRADO, Item, caja_abierta, rol

MAX_CANTIDAD = 99


def leer_carrito(request):
    """'plato_id:cantidad' de cada línea -> [(plato, cantidad)] solo con platos disponibles de la carta."""
    cantidades = {}
    for linea in request.POST.getlist('linea'):
        pid, _, cant = linea.partition(':')
        if pid.isdigit() and cant.isdigit() and 0 < int(cant) <= MAX_CANTIDAD:
            cantidades[int(pid)] = min(cantidades.get(int(pid), 0) + int(cant), MAX_CANTIDAD)
    platos = Plato.objects.filter(pk__in=cantidades, disponible=True)
    return [(p, cantidades[p.pk]) for p in platos]


def con_cocina(request):
    """¿Esta sucursal manda a cocina? (plan con cocina y pantalla de cocina o ticket)."""
    return request.sucursal.plan.mesas


@rol(CAJA)
def venta(request):
    turno = caja_abierta()
    if request.method == 'POST':
        if not turno:
            messages.warning(request, 'Primero hay que abrir la caja.')
            return redirect('caja')
        carrito = leer_carrito(request)
        total = sum((p.precio * c for p, c in carrito), 0)
        form = CobrarForm(request.POST, platos=total, es_delivery=False)
        if not carrito:
            messages.error(request, 'Agrega al menos un producto.')
        elif form.is_valid():
            datos = form.cleaned_data
            ahora = timezone.now()
            a_cocina = con_cocina(request) and request.POST.get('cocina') == 'on'
            with transaction.atomic():
                pedido = Pedido.objects.create(
                    tipo=Pedido.Tipo.MOSTRADOR, cliente=request.POST.get('cliente', '').strip()[:100], mesero=request.user,
                    estado=CERRADO, cerrado_en=ahora,
                )
                pago = Pago.objects.create(pedido=pedido, turno=turno, metodo=datos['metodo_pago'], monto=total,
                                           recibido=datos['monto_recibido'], cobrado_por=request.user)
                PedidoItem.objects.bulk_create([
                    PedidoItem(pedido=pedido, plato=p, cantidad=c, precio_unitario=p.precio, pago=pago,
                               estado=Item.EN_COCINA if a_cocina else Item.ENTREGADO, enviado_en=ahora if a_cocina else None)
                    for p, c in carrito
                ])
            return redirect(f"{reverse('recibo', args=[pago.pk])}?imprimir=1&volver=venta")
        for e in form.non_field_errors() + form.errors.get('monto_recibido', []):
            messages.error(request, e)
    categorias = Categoria.objects.prefetch_related('platos')
    conf = Configuracion.actual()
    return render(request, 'restaurante/venta/venta.html', {
        'turno': turno,
        'categorias': [(c, [p for p in c.platos.all() if p.disponible]) for c in categorias],
        'con_cocina': con_cocina(request),
        'cocina_por_defecto': con_cocina(request) and (conf.usa_pantalla or conf.imprime_comanda),
        'metodos': Pago.Metodo.choices,
    })
