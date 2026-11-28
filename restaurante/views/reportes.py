"""Reportes del administrador: ventas, platos, personal y egresos por periodo, con exportación a Excel (CSV)."""
import csv
from collections import defaultdict
from datetime import timedelta

from django.db.models import F, Sum
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from ..forms import FiltroFechasForm
from ..models import Egreso, Pago, Pedido, PedidoItem
from .comun import solo_admin

MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']


def barras(pares):
    """[(etiqueta, valor)] -> filas con % del máximo, para dibujar barras de una sola serie."""
    pares = list(pares)
    maximo = max((v for _, v in pares), default=0) or 1
    return [{'etiqueta': e, 'valor': v, 'pct': round(v / maximo * 100)} for e, v in pares]


def csv_respuesta(nombre, encabezados, filas):
    """CSV que Excel en español abre bien: separador ';', coma decimal y BOM UTF-8."""
    r = HttpResponse(content_type='text/csv; charset=utf-8')
    r['Content-Disposition'] = f'attachment; filename="{nombre}.csv"'
    r.write('﻿')
    w = csv.writer(r, delimiter=';')
    w.writerow(encabezados)
    for fila in filas:
        w.writerow([str(v).replace('.', ',') if hasattr(v, 'quantize') else celda_segura(v) for v in fila])
    return r


def celda_segura(valor):
    """Un texto que empieza con = + - @ se ejecutaría como fórmula en Excel: se neutraliza con una comilla."""
    return f"'{valor}" if isinstance(valor, str) and valor[:1] in ('=', '+', '-', '@', '\t', '\r') else valor


def cajero_de(pago):
    """Quién cobró (los cobros antiguos no lo guardaban: se usa quien abrió la caja)."""
    return pago.cobrado_por or (pago.turno.cajero if pago.turno else None)


def nombre_de(u):
    return (u.get_full_name() or u.username) if u else 'Sin asignar'


@solo_admin
def reportes(request):
    filtro = FiltroFechasForm(request.GET or None)
    desde, hasta = filtro.rango()
    pagos = list(Pago.objects.filter(creado__date__range=(desde, hasta)).select_related('pedido__mesero', 'cobrado_por', 'turno__cajero'))
    egresos = list(Egreso.objects.filter(fecha__range=(desde, hasta)).select_related('empleado'))
    platos = list(
        PedidoItem.objects.filter(pago__creado__date__range=(desde, hasta))
        .values('plato__nombre', 'plato__categoria__nombre')
        .annotate(unidades=Sum('cantidad'), monto=Sum(F('cantidad') * F('precio_unitario')))
        .order_by('-unidades', '-monto')
    )

    avanzado = request.sucursal.plan.reportes_avanzados
    exportar = request.GET.get('exportar') if avanzado else None  # exportar a Excel: reportes avanzados
    if exportar == 'ventas':
        return csv_respuesta(f'ventas_{desde}_{hasta}', ['Fecha', 'Hora', 'Recibo', 'Pedido', 'Destino', 'Método', 'Monto', 'Mesero', 'Cajero'], [
            [timezone.localtime(p.creado).strftime('%d/%m/%Y'), timezone.localtime(p.creado).strftime('%H:%M'), p.pk, p.pedido_id,
             p.pedido.destino, p.get_metodo_display(), p.monto, nombre_de(p.pedido.mesero), nombre_de(cajero_de(p))]
            for p in pagos
        ])
    if exportar == 'platos':
        return csv_respuesta(f'platos_{desde}_{hasta}', ['Plato', 'Categoría', 'Unidades', 'Monto'],
                             [[x['plato__nombre'], x['plato__categoria__nombre'], x['unidades'], x['monto']] for x in platos])
    if exportar == 'egresos':
        return csv_respuesta(f'egresos_{desde}_{hasta}', ['Fecha', 'Tipo', 'Detalle', 'Empleado', 'Proveedor', 'Comprobante', 'Cómo se pagó', 'Monto'], [
            [e.fecha.strftime('%d/%m/%Y'), e.get_categoria_display(), e.descripcion, e.empleado and nombre_de(e.empleado) or '',
             e.proveedor, e.comprobante, e.get_metodo_display(), e.monto] for e in egresos
        ])

    ventas = sum((p.monto for p in pagos), 0)
    total_egresos = sum((e.monto for e in egresos), 0)

    # Ventas en el tiempo: por día hasta ~2 meses; si el rango es mayor, por mes.
    dias = (hasta - desde).days + 1
    if dias <= 62:
        serie = {desde + timedelta(days=n): 0 for n in range(dias)}
        for p in pagos:
            serie[timezone.localdate(p.creado)] += p.monto
        tiempo = barras((d.strftime('%d/%m'), v) for d, v in serie.items())
    else:
        serie = defaultdict(int)
        for p in pagos:
            d = timezone.localdate(p.creado)
            serie[(d.year, d.month)] += p.monto
        tiempo = barras((f'{MESES[m - 1]} {a}', serie[(a, m)]) for a, m in sorted(serie))

    montos_hora = defaultdict(int)
    for p in pagos:
        montos_hora[timezone.localtime(p.creado).hour] += p.monto
    horas = barras((f'{h}h', montos_hora[h]) for h in range(min(montos_hora, default=0), max(montos_hora, default=-1) + 1))

    def agrupar(clave):
        montos = defaultdict(int)
        for p in pagos:
            montos[clave(p)] += p.monto
        return barras(sorted(montos.items(), key=lambda x: -x[1]))

    por_categoria = defaultdict(int)
    for x in platos:
        por_categoria[x['plato__categoria__nombre']] += x['monto']
    egresos_cat = defaultdict(int)
    for e in egresos:
        egresos_cat[e.get_categoria_display()] += e.monto
    llevar = PedidoItem.objects.filter(pago__creado__date__range=(desde, hasta), para_llevar=True).aggregate(u=Sum('cantidad'))['u'] or 0

    return render(request, 'restaurante/reportes/reportes.html', {
        'avanzado': avanzado, 'filtro': filtro, 'desde': desde, 'hasta': hasta, 'consulta': request.GET.urlencode(),
        'ventas': ventas, 'n_cobros': len(pagos), 'ticket': ventas / len(pagos) if pagos else 0,
        'egresos_total': total_egresos, 'utilidad': ventas - total_egresos,
        'unidades': sum(x['unidades'] for x in platos), 'unidades_llevar': llevar,
        'tiempo': tiempo, 'por_dia': dias <= 62, 'horas': horas,
        'por_metodo': agrupar(lambda p: p.get_metodo_display()),
        'por_tipo': agrupar(lambda p: dict(Pedido.Tipo.choices)[p.pedido.tipo]),
        'por_mesero': agrupar(lambda p: nombre_de(p.pedido.mesero)),
        'por_cajero': agrupar(lambda p: nombre_de(cajero_de(p))),
        'platos': barras((x['plato__nombre'], x['unidades']) for x in platos[:15]),
        'platos_detalle': platos[:15],
        'por_categoria': barras(sorted(por_categoria.items(), key=lambda x: -x[1])),
        'egresos_cat': barras(sorted(egresos_cat.items(), key=lambda x: -x[1])),
    })
