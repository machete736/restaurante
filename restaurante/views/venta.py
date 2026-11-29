"""Venta rápida (mostrador): la cajera toca los productos, cobra y sale el recibo, todo en una pantalla.

Crea un pedido tipo "Venta rápida" ya cerrado, con un solo cobro. Disponible en todos los planes.
"""
from decimal import Decimal

from django.contrib import messages
from django.shortcuts import redirect, render

from ..cobros import CobroError, vender
from ..forms import CobrarForm
from ..models import Categoria, Configuracion, MetodoPago, Pago, Plato
from .comun import CAJA, caja_abierta, rol
from .facturacion import cliente_factura, destino_tras_cobro, facturar
from .qr import crear_cobro_qr, qr_automatico
from ..stock import faltantes, platos_sin_stock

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
        llevar = request.POST.get('llevar') == 'on'
        falta = faltantes([(p.pk, c, llevar) for p, c in carrito])
        if not carrito:
            messages.error(request, 'Agrega al menos un producto.')
        elif falta:
            messages.error(request, 'No alcanza el stock: falta ' + ', '.join(falta) + '.')
        elif form.is_valid():
            datos = form.cleaned_data
            lineas = [(p.pk, c, str(p.precio)) for p, c in carrito]
            cliente = request.POST.get('cliente', '').strip()[:100]
            a_cocina = con_cocina(request) and request.POST.get('cocina') == 'on'
            fac_cliente, fac_form = cliente_factura(request)
            if fac_form is not None and fac_form.errors:
                messages.error(request, 'Revisa los datos de la factura.')
                return redirect('venta')
            if datos['metodo_pago'] == MetodoPago.QR and qr_automatico(request.sucursal):
                cobro = crear_cobro_qr(request, total, {'tipo': 'venta', 'lineas': lineas, 'cliente': cliente, 'cocina': a_cocina, 'llevar': llevar,
                                                        'factura': fac_cliente})
                return redirect('qr_esperar', cobro.pk)
            try:
                pago = vender([(pid, c, Decimal(pr)) for pid, c, pr in lineas], datos['metodo_pago'], datos['monto_recibido'],
                              cliente, a_cocina, request.user, turno, llevar=llevar)
            except CobroError as e:
                messages.error(request, str(e))
                return redirect('venta')
            return redirect(destino_tras_cobro(pago, facturar(request, pago, fac_cliente) if fac_cliente else None, '&volver=venta'))
        for e in form.non_field_errors() + form.errors.get('monto_recibido', []):
            messages.error(request, e)
    categorias = Categoria.objects.prefetch_related('platos')
    conf = Configuracion.actual()
    return render(request, 'restaurante/venta/venta.html', {
        'turno': turno,
        'sin_stock': platos_sin_stock(),
        'fac_form': cliente_factura(request)[1],
        'categorias': [(c, [p for p in c.platos.all() if p.disponible]) for c in categorias],
        'con_cocina': con_cocina(request),
        'cocina_por_defecto': con_cocina(request) and (conf.usa_pantalla or conf.imprime_comanda),
        'metodos': Pago.Metodo.choices,
    })
