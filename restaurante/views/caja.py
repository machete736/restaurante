"""Caja: cobros (también parciales), recibos, turnos con corte y egresos."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from ..forms import AbrirTurnoForm, CerrarTurnoForm, CobrarForm
from ..cobros import CobroError, cobrar_pedido
from ..models import Configuracion, MetodoPago, Pago, Pedido, Turno
from .facturacion import cliente_factura, destino_tras_cobro, facturar
from .qr import crear_cobro_qr, qr_automatico
from .comun import ABIERTO, ANULADO, CAJA, Item, caja_abierta, puede_cerrar, rol, solo_admin


@rol(CAJA)
def caja(request):
    abiertos = list(Pedido.objects.filter(estado=ABIERTO).select_related('mesa').prefetch_related('items', 'pagos'))
    pagos_hoy = Pago.objects.filter(creado__date=timezone.localdate()).select_related('pedido__mesa')
    turno = caja_abierta()
    return render(request, 'restaurante/caja/caja.html', {
        'turno': turno,
        'puede_cerrar': puede_cerrar(request.user, turno),
        'resumen': turno.resumen() if turno else None,
        'abrir_form': AbrirTurnoForm(),
        'por_cobrar': [p for p in abiertos if p.saldo > 0 or not p.pagos.all()],
        'pagados_en_mesa': [p for p in abiertos if p.saldo <= 0 and p.pagos.all()],
        'pagos_hoy': pagos_hoy,
        'total_dia': pagos_hoy.aggregate(t=Sum('monto'))['t'] or 0,
    })


@rol(CAJA)
def cobrar(request, pk):
    """Cobra lo que falta pagar del pedido. Se puede cobrar varias veces (antes o después de consumir)."""
    pedido = get_object_or_404(Pedido.objects.select_related('mesa'), pk=pk, estado=ABIERTO)
    turno = caja_abierta()
    if not turno:
        messages.warning(request, 'Primero hay que abrir la caja.')
        return redirect('caja')
    pendientes = list(pedido.items.filter(pago__isnull=True).select_related('plato'))
    if request.method == 'POST':
        # Solo los platos que la cajera tenía en pantalla: lo agregado después queda para otro cobro.
        ids = {int(i) for i in request.POST.getlist('items') if i.isdigit()}
        pendientes = [i for i in pendientes if i.pk in ids]
    platos = sum((i.subtotal for i in pendientes), 0)
    es_delivery = pedido.tipo == Pedido.Tipo.DELIVERY
    form = CobrarForm(request.POST or None, platos=platos, es_delivery=es_delivery,
                      initial={'costo_envio': pedido.envio_pendiente})
    if request.method == 'POST' and form.is_valid():
        if not pendientes:
            messages.error(request, 'No hay platos por cobrar en este pedido.')
            return redirect('caja')
        datos = form.cleaned_data
        ids = [i.pk for i in pendientes]
        cliente, fac_form = cliente_factura(request)
        if fac_form is not None and fac_form.errors:
            messages.error(request, 'Revisa los datos de la factura.')
            return redirect('cobrar', pedido.pk)
        if datos['metodo_pago'] == MetodoPago.QR and qr_automatico(request.sucursal):
            cobro = crear_cobro_qr(request, datos['total'], {
                'tipo': 'pedido', 'pedido': pedido.pk, 'items': ids, 'costo_envio': str(datos['costo_envio']), 'liberar': datos['liberar'],
                'factura': cliente,
            })
            return redirect('qr_esperar', cobro.pk)
        try:
            pago = cobrar_pedido(pedido.pk, ids, datos['metodo_pago'], datos['costo_envio'], datos['monto_recibido'],
                                 datos['liberar'], request.user, turno)
        except CobroError as e:
            messages.error(request, str(e))
            return redirect('caja')
        return redirect(destino_tras_cobro(pago, facturar(request, pago, cliente) if cliente else None))
    return render(request, 'restaurante/caja/cobrar.html', {
        'pedido': pedido,
        'items': pendientes,
        'ya_pagados': pedido.items.filter(pago__isnull=False).count(),
        'platos': platos,
        'total': platos + pedido.envio_pendiente,
        'es_delivery': es_delivery,
        'es_mesa': pedido.tipo == Pedido.Tipo.MESA,
        'form': form,
        'sin_entregar': [i for i in pendientes if i.estado not in (Item.ENTREGADO, Item.PENDIENTE)],
        'fac_form': cliente_factura(request)[1],
    })


@rol(CAJA)
@require_POST
def anular(request, pk):
    # Solo pedidos sin cobros: lo que ya se cobró (recibo entregado) no se anula.
    anulado = Pedido.objects.filter(pk=pk, estado=ABIERTO, pagos__isnull=True).update(estado=ANULADO, actualizado=timezone.now())
    if anulado:
        messages.info(request, f'Pedido #{pk} anulado.')
    else:
        messages.error(request, f'El pedido #{pk} ya tiene cobros: no se puede anular.')
    return redirect('caja')


@rol(CAJA)
def recibo(request, pk):
    pago = get_object_or_404(Pago.objects.select_related('pedido__mesa', 'pedido__mesero', 'turno__cajero', 'cobrado_por'), pk=pk)
    items = list(pago.items.select_related('plato'))
    # Venta rápida sin cocina (bebidas, productos listos): no hay comanda que imprimir.
    sin_cocina = pago.pedido.tipo == Pedido.Tipo.MOSTRADOR and not any(i.enviado_en for i in items)
    return render(request, 'restaurante/caja/recibo.html', {
        'pago': pago,
        'pedido': pago.pedido,
        'copia_cocina': Configuracion.actual().imprime_comanda and not sin_cocina,
        'factura': getattr(pago, 'factura', None),
        'fac_form': cliente_factura(request)[1] if not hasattr(pago, 'factura') else None,
        'volver': 'venta' if request.GET.get('volver') == 'venta' else 'caja',
        'items_servir': [i for i in items if not i.para_llevar],
        'items_llevar': [i for i in items if i.para_llevar],
        'imprimir': 'imprimir' in request.GET,
    })


# --- Turnos y corte -------------------------------------------------------

@rol(CAJA)
@require_POST
def abrir_turno(request):
    form = AbrirTurnoForm(request.POST)
    abierta = caja_abierta()
    if abierta:
        quien = 'tú' if abierta.cajero_id == request.user.pk else (abierta.cajero.get_full_name() or abierta.cajero.username)
        messages.warning(request, f'La caja ya está abierta (la abrió {quien} a las {timezone.localtime(abierta.abierto_en):%H:%M}). '
                                  'Solo puede haber una caja abierta.')
    elif form.is_valid():
        turno = form.save(commit=False)
        turno.cajero = request.user
        try:
            with transaction.atomic():
                turno.save()
            messages.success(request, 'Caja abierta. ¡Buen turno!')
        except IntegrityError:  # otro usuario la abrió en el mismo instante
            messages.warning(request, 'Otra persona acaba de abrir la caja.')
    else:
        messages.error(request, 'Monto inicial inválido.')
    siguiente = request.POST.get('siguiente', '')
    if not url_has_allowed_host_and_scheme(siguiente, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        siguiente = 'caja'
    return redirect(siguiente or 'caja')


@rol(CAJA)
def cerrar_turno(request):
    turno = caja_abierta()
    if not turno:
        return redirect('caja')
    if not puede_cerrar(request.user, turno):
        messages.error(request, f'Solo {turno.cajero.get_full_name() or turno.cajero.username} o un administrador pueden cerrar esta caja.')
        return redirect('caja')
    form = CerrarTurnoForm(request.POST or None, instance=turno)
    if request.method == 'POST' and form.is_valid():
        turno = form.save(commit=False)
        turno.cerrado_en = timezone.now()
        turno.save()
        return redirect(f"{reverse('corte', args=[turno.pk])}?imprimir=1")
    return render(request, 'restaurante/caja/cerrar_turno.html', {
        'turno': turno, 'resumen': turno.resumen(), 'form': form,
        'pendientes': Pedido.objects.filter(estado=ABIERTO).count(),
    })


@login_required
def corte(request, pk):
    turno = get_object_or_404(Turno.objects.select_related('cajero'), pk=pk)
    if not puede_cerrar(request.user, turno):
        raise PermissionDenied
    return render(request, 'restaurante/caja/corte.html', {
        'turno': turno, 'resumen': turno.resumen(), 'imprimir': 'imprimir' in request.GET,
    })


@solo_admin
def turnos(request):
    lista = Turno.objects.select_related('cajero')[:50]
    return render(request, 'restaurante/caja/turnos.html', {'turnos': [(t, t.resumen()) for t in lista]})
