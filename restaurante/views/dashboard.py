"""Dashboard del administrador: cómo va el día, qué pasa ahora mismo y qué necesita atención."""
from collections import defaultdict
from datetime import timedelta

from django.db.models import F, Min, Q, Sum
from django.shortcuts import render
from django.utils import timezone

from ..models import Configuracion, Egreso, Existencia, Mesa, Pago, Pedido, PedidoItem, Reserva, Turno
from .comun import ABIERTO, ANULADO, Item, solo_admin
from .reportes import barras


def variacion(hoy, ayer):
    """% de cambio contra ayer (None si ayer fue 0)."""
    return None if not ayer else round((hoy - ayer) / ayer * 100)


@solo_admin
def dashboard(request):
    conf = Configuracion.actual()
    ahora = timezone.localtime()
    hoy, ayer = ahora.date(), ahora.date() - timedelta(days=1)
    desde = hoy - timedelta(days=6)

    pagos = list(Pago.objects.filter(creado__date__gte=desde).select_related('pedido', 'turno__cajero'))
    por_dia = {desde + timedelta(days=n): 0 for n in range(7)}
    for p in pagos:
        por_dia[timezone.localdate(p.creado)] += p.monto
    de_hoy = [p for p in pagos if timezone.localdate(p.creado) == hoy]
    # Ayer hasta esta misma hora: comparación justa a mitad de jornada.
    ayer_a_esta_hora = sum((p.monto for p in pagos if timezone.localdate(p.creado) == ayer
                            and timezone.localtime(p.creado).time() <= ahora.time()), 0)
    ventas_hoy = por_dia[hoy]
    egresos_hoy = Egreso.objects.filter(fecha=hoy).aggregate(t=Sum('monto'))['t'] or 0

    por_hora = defaultdict(int)
    for p in de_hoy:
        por_hora[timezone.localtime(p.creado).hour] += p.monto
    horas = barras((f'{h}h', por_hora[h]) for h in range(min(por_hora, default=ahora.hour), ahora.hour + 1))

    def desglose(clave, etiquetas):
        montos = defaultdict(int)
        for p in de_hoy:
            montos[clave(p)] += p.monto
        return barras((etiquetas[k], montos[k]) for k in etiquetas if montos[k])

    top = list(
        PedidoItem.objects.filter(pago__creado__date=hoy).values('plato__nombre')
        .annotate(unidades=Sum('cantidad'), monto=Sum(F('cantidad') * F('precio_unitario'))).order_by('-unidades')[:5]
    )

    # Ahora mismo
    mesas = list(Mesa.objects.filter(activa=True))
    abiertos = {p.mesa_id: p for p in Pedido.objects.filter(estado=ABIERTO, tipo=Pedido.Tipo.MESA).prefetch_related('items', 'pagos')}
    for m in mesas:
        p = abiertos.get(m.pk)
        m.estado_dash = ('libre' if not p else 'listo' if any(i.estado == Item.LISTO for i in p.items.all())
                         else 'pagada' if p.pagos.all() and p.saldo <= 0 else 'ocupada')
        m.pedido_dash = p
    en_cocina = PedidoItem.objects.filter(estado=Item.EN_COCINA).exclude(pedido__estado=ANULADO)
    demoradas = (Pedido.objects.exclude(estado=ANULADO).filter(items__estado=Item.EN_COCINA)
                 .annotate(desde=Min('items__enviado_en'))
                 .filter(desde__lte=timezone.now() - timedelta(minutes=conf.cocina_demora)).select_related('mesa'))
    sin_enviar = (Pedido.objects.filter(estado=ABIERTO, items__estado=Item.PENDIENTE, items__pago__isnull=True)
                  .filter(actualizado__lte=timezone.now() - timedelta(minutes=10))
                  .select_related('mesa').distinct())
    entregas = list(Pedido.objects.filter(tipo__in=[Pedido.Tipo.LLEVAR, Pedido.Tipo.DELIVERY], entregado_en__isnull=True)
                    .exclude(estado=ANULADO).prefetch_related('items'))
    etapas = defaultdict(int)
    for p in entregas:
        etapas[p.etapa] += 1

    stock_bajo = 0
    if request.sucursal.plan.inventario:  # insumos activos en o bajo su mínimo
        stock_bajo = Existencia.objects.filter(insumo__activo=True, cantidad__lte=F('minimo')).count()
    return render(request, 'restaurante/dashboard/dashboard.html', {
        'stock_bajo': stock_bajo,
        'saludo': 'Buenos días' if ahora.hour < 12 else 'Buenas tardes' if ahora.hour < 19 else 'Buenas noches',
        'ventas_hoy': ventas_hoy, 'variacion': variacion(ventas_hoy, ayer_a_esta_hora), 'ayer_a_esta_hora': ayer_a_esta_hora,
        'cobros_hoy': len(de_hoy), 'ticket_promedio': ventas_hoy / len(de_hoy) if de_hoy else 0,
        'egresos_hoy': egresos_hoy, 'neto_hoy': ventas_hoy - egresos_hoy,
        'semana': sum(por_dia.values()),
        'dias': barras((('Hoy' if d == hoy else d.strftime('%a %d')), v) for d, v in por_dia.items()),
        'horas': horas,
        'por_metodo': desglose(lambda p: p.metodo, dict(Pago.Metodo.choices)),
        'por_tipo': desglose(lambda p: p.pedido.tipo, dict(Pedido.Tipo.choices)),
        'top': barras((t['plato__nombre'], t['unidades']) for t in top),
        'mesas': mesas, 'mesas_ocupadas': len(abiertos),
        'en_cocina': en_cocina.count(), 'demoradas': list(demoradas), 'sin_enviar': list(sin_enviar),
        'entregas_etapas': etapas, 'entregas_activas': len(entregas),
        'reservas_hoy': list(Reserva.objects.filter(fecha=hoy, estado__in=Reserva.ACTIVAS, hora__gte=(ahora - timedelta(minutes=30)).time()).select_related('mesa')[:6]),
        'cajas_abiertas': [(t, t.resumen()) for t in Turno.objects.filter(cerrado_en__isnull=True).select_related('cajero')],
        'ultimos': [p for p in sorted(de_hoy, key=lambda p: p.creado, reverse=True)][:8],
        'por_cobrar': Pedido.objects.filter(estado=ABIERTO).filter(Q(items__pago__isnull=True)).distinct().count(),
    })
