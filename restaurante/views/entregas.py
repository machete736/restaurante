"""Tablero de delivery y para llevar: nuevo → preparando → listo → en camino → entregado.

Al despachar un delivery se elige el repartidor de la lista y lo que se le paga por el viaje (lo decide el vendedor);
el pedido se le manda por WhatsApp. El repartidor no cobra: el cliente paga antes (aunque sea una parte) al local.
"""
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..forms.delivery import RepartidorForm
from ..models import Configuracion, Egreso, Pedido, Repartidor
from ..templatetags.restaurante import whatsapp
from .comun import ANULADO, CAJA, MESERO, Item, caja_abierta, requiere, rol, solo_admin


def dinero(n):
    return f'{n:,.2f}'.replace(',', ' ').replace('.', ',').replace(' ', '.')


def mensaje_repartidor(pedido, conf=None):
    """Texto para el repartidor: a dónde, qué lleva, cuánto se pagó y cuánto falta, y su pago por el viaje."""
    conf = conf or Configuracion.actual()
    m = conf.moneda
    lineas = [f'*{conf.nombre} · Pedido #{pedido.pk}*']
    if pedido.cliente or pedido.telefono:
        lineas.append(f'Cliente: {pedido.cliente or "Sin nombre"}{" · " + pedido.telefono if pedido.telefono else ""}')
    lineas.append(f'Dirección: {pedido.direccion}')
    if pedido.lat is not None:
        lineas.append(f'Ubicación: https://www.google.com/maps/dir/?api=1&destination={pedido.lat},{pedido.lng}')
    elif pedido.enlace_ubicacion:
        lineas.append(f'Ubicación: {pedido.enlace_ubicacion}')
    if pedido.hora_entrega:
        lineas.append(f'Entregar a las {pedido.hora_entrega:%H:%M}')
    lineas.append('')
    lineas.append('*Lleva:*')
    for i in pedido.items.all():
        lineas.append(f'• {i.cantidad} x {i.plato.nombre}{" (" + i.nota + ")" if i.nota else ""}')
    if pedido.notas:
        lineas.append(f'Nota: {pedido.notas}')
    lineas.append('')
    total = pedido.total
    lineas.append(f'Total: {m} {dinero(total)} · Pagado: {m} {dinero(pedido.pagado)}')
    lineas.append(f'Falta: {m} {dinero(pedido.saldo)}' if pedido.saldo > 0 else '✅ Pagado completo')
    if pedido.pago_repartidor:
        lineas.append(f'Tu pago por el viaje: {m} {dinero(pedido.pago_repartidor)}')
    return '\n'.join(lineas)


def enlace_repartidor(pedido, conf=None):
    conf = conf or Configuracion.actual()
    if not pedido.repartidor_ref_id:
        return ''
    url = whatsapp(pedido.repartidor_ref.telefono, conf.codigo_pais)
    return f'{url}?text={quote(mensaje_repartidor(pedido, conf))}' if url else ''


def lista_repartidores():
    """Repartidores activos con cuántos pedidos llevan ahora (para elegir al que está libre)."""
    return Repartidor.objects.filter(activo=True).annotate(
        en_camino=Count('pedidos', filter=Q(pedidos__en_camino_en__isnull=False, pedidos__entregado_en__isnull=True))
    ).order_by('en_camino', 'nombre')


def numero(texto):
    try:
        n = Decimal((texto or '0').strip().replace(',', '.') or '0')
    except InvalidOperation:
        return None
    return n if n.is_finite() and n >= 0 else None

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
    conf = Configuracion.actual()
    for p in columnas['en_camino']:
        p.wa_repartidor = enlace_repartidor(p, conf)
    despachado = None
    if request.GET.get('wa', '').isdigit():
        despachado = next((p for p in columnas['en_camino'] if p.pk == int(request.GET['wa'])), None)
    repartidores = lista_repartidores()
    return render(request, 'restaurante/entregas/tablero.html', {
        'columnas': [(clave, nombre, icono, columnas[clave]) for clave, nombre, icono in COLUMNAS],
        'firma': ';'.join(f'{p.pk}:{p.etapa}' for p in pedidos),
        'n_listos': len(columnas['listo']),
        'repartidores': repartidores, 'despachado': despachado,
    })


@rol(MESERO, CAJA)
@require_POST
@requiere('mesas')
def salir(request, pk):
    pedido = get_object_or_404(Pedido.objects.prefetch_related('pagos'), pk=pk, tipo=Pedido.Tipo.DELIVERY, entregado_en__isnull=True)
    volver = request.POST.get('volver') or 'entregas'
    if pedido.pagado <= 0:
        messages.error(request, f'{pedido.destino}: el cliente tiene que pagar antes (aunque sea una parte) para que salga el delivery.')
        return redirect(volver)
    rid = request.POST.get('repartidor_ref', '')
    repartidor = Repartidor.objects.filter(pk=rid, activo=True).first() if rid.isdigit() else None
    pago = numero(request.POST.get('pago_repartidor'))
    if repartidor is None or pago is None:
        messages.error(request, 'Elige el repartidor y escribe cuánto se le paga por el viaje (0 si nada).')
        return redirect(volver)
    pedido.repartidor_ref, pedido.repartidor, pedido.pago_repartidor = repartidor, repartidor.nombre, pago.quantize(Decimal('0.01'))
    pedido.en_camino_en = timezone.now()
    pedido.save(update_fields=['repartidor_ref', 'repartidor', 'pago_repartidor', 'en_camino_en', 'actualizado'])
    pedido.items.filter(estado=Item.LISTO).update(estado=Item.ENTREGADO)
    messages.success(request, f'{pedido.destino}: salió con {repartidor.nombre}. Mándale el pedido por WhatsApp.')
    return redirect(f"{redirect(volver).url}?wa={pedido.pk}" if volver == 'entregas' else volver)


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


# --- Repartidores y lo que se les paga --------------------------------------

def viajes_por_pagar():
    return Pedido.objects.filter(repartidor_ref__isnull=False, en_camino_en__isnull=False, pago_repartidor__gt=0,
                                 pago_repartidor_egreso__isnull=True).exclude(estado=ANULADO)


@rol(CAJA)
@requiere('mesas')
def repartidores(request):
    deudas = {r['repartidor_ref']: r for r in viajes_por_pagar().values('repartidor_ref').annotate(n=Count('pk'), total=Sum('pago_repartidor'))}
    lista = list(Repartidor.objects.annotate(
        en_camino=Count('pedidos', filter=Q(pedidos__en_camino_en__isnull=False, pedidos__entregado_en__isnull=True)),
        viajes_hoy=Count('pedidos', filter=Q(pedidos__en_camino_en__date=timezone.localdate()))))
    for r in lista:
        d = deudas.get(r.pk, {})
        r.por_pagar, r.n_por_pagar = d.get('total') or 0, d.get('n') or 0
    return render(request, 'restaurante/entregas/repartidores.html', {
        'repartidores': lista, 'metodos': Egreso.Metodo.choices, 'turno': caja_abierta(),
        'ultimos': Pedido.objects.filter(repartidor_ref__isnull=False, en_camino_en__isnull=False)
                   .select_related('repartidor_ref', 'pago_repartidor_egreso').order_by('-en_camino_en')[:20],
    })


@solo_admin
@requiere('mesas')
def repartidor_form(request, pk=None):
    obj = get_object_or_404(Repartidor, pk=pk) if pk else None
    form = RepartidorForm(request.POST or None, instance=obj)
    if request.method == 'POST' and form.is_valid():
        r = form.save()
        messages.success(request, f'Repartidor {r.nombre} guardado.')
        return redirect('repartidores')
    return render(request, 'restaurante/entregas/repartidor_form.html', {'form': form, 'obj': obj})


@rol(CAJA)
@require_POST
@requiere('mesas')
def repartidor_pagar(request, pk):
    """Paga al repartidor sus viajes pendientes: queda en Egresos como "Sueldo / pago a empleado"."""
    r = get_object_or_404(Repartidor, pk=pk)
    metodo = request.POST.get('metodo', Egreso.Metodo.CAJA)
    if metodo not in Egreso.Metodo.values:
        return redirect('repartidores')
    with transaction.atomic():
        viajes = list(viajes_por_pagar().select_for_update().filter(repartidor_ref=r))
        total = sum((p.pago_repartidor for p in viajes), Decimal(0))
        if not viajes:
            messages.info(request, f'{r.nombre} no tiene viajes por pagar.')
            return redirect('repartidores')
        turno = caja_abierta() if metodo == Egreso.Metodo.CAJA else None
        if metodo == Egreso.Metodo.CAJA:
            disponible = turno.resumen()['efectivo_esperado'] if turno else 0
            if not turno or total > disponible:
                messages.error(request, 'Primero hay que abrir la caja.' if not turno else f'En la caja solo hay {disponible:.2f} en efectivo.')
                return redirect('repartidores')
        dias = sorted({timezone.localtime(p.en_camino_en).strftime('%d/%m') for p in viajes})
        egreso = Egreso.objects.create(
            categoria=Egreso.Categoria.SUELDO, monto=total, metodo=metodo, turno=turno, registrado_por=request.user,
            proveedor=r.nombre[:100], descripcion=f'Delivery: {len(viajes)} viaje(s) de {r.nombre} ({", ".join(dias)})'[:200])
        Pedido.objects.filter(pk__in=[p.pk for p in viajes]).update(pago_repartidor_egreso=egreso)
    messages.success(request, f'Pagado a {r.nombre}: {total:.2f} por {len(viajes)} viaje(s). Quedó en Egresos.')
    return redirect('repartidores')
