"""Egresos: sueldos, adelantos, compras, servicios... con filtros y exportación."""
from collections import defaultdict

from django.contrib import messages
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from ..forms import EgresoForm, FiltroFechasForm
from ..models import Egreso
from .comun import CAJA, caja_abierta, es_admin, rol, solo_admin
from .reportes import barras, csv_respuesta, nombre_de


@rol(CAJA)
def egresos(request):
    turno = caja_abierta()
    form = EgresoForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        egreso = form.save(commit=False)
        if egreso.de_caja:
            disponible = turno.resumen()['efectivo_esperado'] if turno else 0
            if not turno:
                form.add_error('metodo', 'Para pagar con el efectivo de la caja, primero hay que abrir la caja.')
            elif egreso.monto > disponible:
                # No puede salir de la caja más efectivo del que hay: el corte quedaría en negativo.
                form.add_error('monto', f'En la caja solo hay {disponible:.2f} en efectivo.')
            if form.errors:
                return render(request, 'restaurante/egresos/egresos.html', contexto(request, form, turno))
            egreso.turno = turno
        egreso.registrado_por = request.user
        egreso.save()
        messages.success(request, f'Egreso registrado: {egreso.get_categoria_display()} · {egreso.monto}')
        return redirect(f"{request.path}?{request.GET.urlencode()}")
    if request.GET.get('exportar'):
        datos = contexto(request, form, turno)
        return csv_respuesta(f"egresos_{datos['desde']}_{datos['hasta']}",
                             ['Fecha', 'Tipo', 'Detalle', 'Empleado', 'Proveedor', 'Comprobante', 'Cómo se pagó', 'Monto', 'Registró'], [
            [e.fecha.strftime('%d/%m/%Y'), e.get_categoria_display(), e.descripcion, e.empleado and nombre_de(e.empleado) or '',
             e.proveedor, e.comprobante, e.get_metodo_display(), e.monto, nombre_de(e.registrado_por)]
            for e in datos['egresos']
        ])
    return render(request, 'restaurante/egresos/egresos.html', contexto(request, form, turno))


def contexto(request, form, turno):
    filtro = FiltroFechasForm(request.GET or None)
    desde, hasta = filtro.rango()
    lista = Egreso.objects.filter(fecha__range=(desde, hasta)).select_related('empleado', 'registrado_por')
    if not es_admin(request.user):
        lista = lista.filter(registrado_por=request.user)
    categoria, empleado = request.GET.get('categoria', ''), request.GET.get('empleado', '')
    if categoria:
        lista = lista.filter(categoria=categoria)
    if empleado.isdigit():
        lista = lista.filter(empleado_id=empleado)
    lista = list(lista)
    por_categoria, por_empleado = defaultdict(int), defaultdict(int)
    for e in lista:
        por_categoria[e.get_categoria_display()] += e.monto
        if e.empleado:
            por_empleado[nombre_de(e.empleado)] += e.monto
    return {
        'form': form, 'turno': turno, 'efectivo_caja': turno.resumen()['efectivo_esperado'] if turno else 0, 'egresos': lista, 'filtro': filtro, 'desde': desde, 'hasta': hasta,
        'categoria': categoria, 'empleado': empleado, 'categorias': Egreso.Categoria.choices,
        'empleados': User.objects.filter(pk__in=Egreso.objects.filter(empleado__isnull=False).values('empleado')).order_by('first_name'),
        'total': sum((e.monto for e in lista), 0),
        'total_caja': sum((e.monto for e in lista if e.de_caja), 0),
        'por_categoria': barras(sorted(por_categoria.items(), key=lambda x: -x[1])),
        'por_empleado': barras(sorted(por_empleado.items(), key=lambda x: -x[1])),
        'con_empleado': [c.value for c in Egreso.CON_EMPLEADO],
    }


@solo_admin
@require_POST
def egreso_borrar(request, pk):
    egreso = get_object_or_404(Egreso, pk=pk)
    if egreso.turno and egreso.turno.cerrado_en:
        messages.error(request, 'Ese egreso pertenece a un corte de caja ya cerrado: no se puede borrar.')
    else:
        egreso.delete()
        messages.info(request, 'Egreso borrado.')
    return redirect('egresos')
