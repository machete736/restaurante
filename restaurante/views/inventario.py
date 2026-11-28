"""Inventario (stock por sucursal, compras, mermas, conteos, kárdex) y recetas de los platos."""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from ..forms.inventario import InsumoForm, MovimientoForm, RecetaLineaForm
from ..models import Existencia, Insumo, Movimiento, Plato, RecetaLinea
from ..stock import StockInsuficiente, Tipo, ajustar, existencia, mover
from .comun import CAJA, requiere, rol, solo_admin


@rol(CAJA)
@requiere('inventario')
def inventario(request):
    form = MovimientoForm(request.POST or None, initial={'tipo': request.GET.get('tipo', Tipo.COMPRA), 'insumo': request.GET.get('insumo')})
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        if d['tipo'] == Tipo.AJUSTE:
            m = ajustar(d['insumo'], d['cantidad'], usuario=request.user, nota=d['nota'])
            messages.success(request, f'{d["insumo"].nombre}: stock ajustado a {d["cantidad"]:g}.' if m else 'El conteo coincide con el sistema.')
        else:
            signo = 1 if d['tipo'] == Tipo.COMPRA else -1
            try:
                mover(d['insumo'], signo * d['cantidad'], d['tipo'], usuario=request.user, costo_unitario=d['costo_unitario'], nota=d['nota'])
            except StockInsuficiente as e:
                messages.error(request, f'{e} La merma no puede ser mayor al stock.')
                return redirect('inventario')
            messages.success(request, f'{"Entrada" if signo > 0 else "Salida"} de {d["cantidad"]:g} {d["insumo"].unidad} de {d["insumo"].nombre} registrada.')
        return redirect('inventario')
    stock = {e.insumo_id: e for e in Existencia.objects.all()}
    insumos = list(Insumo.objects.filter(activo=True))
    for i in insumos:
        i.ex = stock.get(i.pk) or Existencia(insumo=i)
    filtro = request.GET.get('ver', '')
    if filtro in ('bajo', 'agotado'):
        insumos = [i for i in insumos if i.ex.estado == filtro or (filtro == 'bajo' and i.ex.estado == 'agotado')]
    todos = [stock.get(i.pk) or Existencia(insumo=i) for i in Insumo.objects.filter(activo=True)]
    return render(request, 'restaurante/inventario/inventario.html', {
        'insumos': insumos, 'form': form, 'ver': filtro, 'tipos': Tipo,
        'n_bajo': sum(e.estado == 'bajo' for e in todos), 'n_agotado': sum(e.estado == 'agotado' for e in todos),
        'valor': sum((max(e.cantidad, 0) * e.insumo.costo for e in todos), 0),
        'ultimos': Movimiento.objects.select_related('insumo', 'usuario')[:12],
    })


@solo_admin
@requiere('inventario')
def insumo_form(request, pk=None):
    insumo = get_object_or_404(Insumo, pk=pk) if pk else None
    ex = Existencia.objects.filter(insumo=insumo).first() if insumo else None
    form = InsumoForm(request.POST or None, instance=insumo, initial={'minimo': ex.minimo if ex else 0})
    if request.method == 'POST' and form.is_valid():
        insumo = form.save()
        ex = existencia(insumo)
        ex.minimo = form.cleaned_data['minimo'] or 0
        ex.save(update_fields=['minimo'])
        messages.success(request, f'Insumo {insumo.nombre} guardado.')
        return redirect('inventario')
    return render(request, 'restaurante/inventario/insumo_form.html', {'form': form, 'obj': insumo})


@rol(CAJA)
@requiere('inventario')
def kardex(request, pk):
    insumo = get_object_or_404(Insumo, pk=pk)
    return render(request, 'restaurante/inventario/kardex.html', {
        'insumo': insumo, 'ex': Existencia.objects.filter(insumo=insumo).first(),
        'movimientos': Movimiento.objects.filter(insumo=insumo).select_related('usuario', 'pago', 'pedido')[:300],
        'platos': RecetaLinea.objects.filter(insumo=insumo).select_related('plato'),
    })


@solo_admin
@requiere('inventario')
def receta(request, plato_pk):
    plato = get_object_or_404(Plato, pk=plato_pk)
    form = RecetaLineaForm(request.POST or None, plato=plato)
    if request.method == 'POST':
        if request.POST.get('quitar', '').isdigit():
            RecetaLinea.objects.filter(plato=plato, pk=request.POST['quitar']).delete()
            return redirect('receta', plato.pk)
        if form.is_valid():
            form.save()
            return redirect('receta', plato.pk)
    lineas = list(plato.receta.select_related('insumo'))
    costo = sum((x.costo for x in lineas), 0)
    return render(request, 'restaurante/inventario/receta.html', {
        'plato': plato, 'lineas': lineas, 'form': form, 'costo': costo,
        'margen': plato.precio - costo, 'margen_pct': round((plato.precio - costo) / plato.precio * 100) if plato.precio else 0,
        'sin_insumos': not Insumo.objects.exists(),
    })


@solo_admin
@requiere('inventario')
@require_POST
def insumo_desactivar(request, pk):
    insumo = get_object_or_404(Insumo, pk=pk)
    insumo.activo = False
    insumo.save(update_fields=['activo'])
    messages.info(request, f'{insumo.nombre} ya no aparece en el inventario (su historial se conserva).')
    return redirect('inventario')
