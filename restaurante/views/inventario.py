"""Inventario (stock por sucursal, compras, mermas, conteos, kárdex) y recetas de los platos."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from datetime import timedelta
from urllib.parse import quote

from django.contrib import messages
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from ..forms.inventario import InsumoForm, MovimientoForm, ProveedorForm, RecetaLineaForm
from ..models import Configuracion, Egreso, Existencia, Insumo, Movimiento, Plato, Proveedor, RecetaLinea
from ..templatetags.restaurante import whatsapp
from ..stock import StockInsuficiente, Tipo, ajustar, existencia, fmt, mover
from .comun import CAJA, caja_abierta, requiere, rol, solo_admin


def numero(texto):
    """'1,5' o '1.5' -> Decimal; vacío o inválido -> None."""
    texto = (texto or '').strip().replace(',', '.')
    if not texto:
        return None
    try:
        n = Decimal(texto)
    except InvalidOperation:
        return None
    return n if n.is_finite() else None


def uso_semanal():
    """{insumo_id: cuánto salió por ventas en los últimos 7 días} (en esta sucursal)."""
    desde = timezone.now() - timedelta(days=7)
    return {r['insumo']: -r['total'] for r in Movimiento.objects.filter(tipo=Tipo.VENTA, creado__gte=desde)
            .values('insumo').annotate(total=Sum('cantidad'))}


def con_stock(insumos=None):
    """Insumos activos con su existencia (i.ex), el % del medidor (lleno = el doble del mínimo),
    lo que se usa por semana (i.semana) y para cuántos días alcanza (i.dias)."""
    stock = {e.insumo_id: e for e in Existencia.objects.all()}
    semana = uso_semanal()
    insumos = list(insumos if insumos is not None else Insumo.objects.filter(activo=True).select_related('proveedor', 'plato_venta'))
    for i in insumos:
        i.ex = stock.get(i.pk) or Existencia(insumo=i)
        i.semana = semana.get(i.pk, 0)
        i.dias = int(i.ex.cantidad * 7 / i.semana) if i.semana else None
        i.ganancia = i.plato_venta.precio - i.costo if i.tipo == Insumo.Tipo.REVENTA and i.plato_venta else None
        tope = i.ex.minimo * 2
        i.pct = 100 if not tope and i.ex.cantidad > 0 else (min(int(i.ex.cantidad / tope * 100), 100) if tope else 0)
        i.pct = max(i.pct, 4) if i.ex.cantidad > 0 else 0
    return insumos


def porciones():
    """Platos con receta y cuántas porciones alcanzan con el stock actual, de menos a más."""
    hay = {e.insumo_id: e.cantidad for e in Existencia.objects.all()}
    alcanza, platos = defaultdict(lambda: None), {}
    for r in RecetaLinea.objects.select_related('plato', 'insumo').filter(plato__disponible=True, insumo__activo=True):
        n = int(hay.get(r.insumo_id, 0) // r.cantidad)
        alcanza[r.plato_id] = n if alcanza[r.plato_id] is None else min(alcanza[r.plato_id], n)
        platos[r.plato_id] = r.plato
    return sorted(((platos[p], n) for p, n in alcanza.items()), key=lambda x: (x[1], x[0].nombre))


@rol(CAJA)
@requiere('inventario')
def inventario(request):
    form = MovimientoForm(request.POST or None, initial={'tipo': request.GET.get('tipo', Tipo.MERMA), 'insumo': request.GET.get('insumo')})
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
    todos = con_stock()
    filtro = request.GET.get('ver', '')
    insumos = todos
    if filtro in ('bajo', 'agotado'):
        insumos = [i for i in todos if i.ex.estado == filtro or (filtro == 'bajo' and i.ex.estado == 'agotado')]
    return render(request, 'restaurante/inventario/inventario.html', {
        'insumos': insumos, 'form': form, 'ver': filtro, 'tipos': Tipo, 'n_insumos': len(todos),
        'n_bajo': sum(i.ex.estado == 'bajo' for i in todos), 'n_agotado': sum(i.ex.estado == 'agotado' for i in todos),
        'valor': sum((i.ex.cantidad * i.costo for i in todos), 0),
        'porciones': [x for x in porciones() if x[1] <= 10][:8],
        'n_comprar': sum(i.ex.minimo > 0 and i.ex.cantidad <= i.ex.minimo for i in todos),
        'ultimos': Movimiento.objects.select_related('insumo', 'usuario')[:12],
    })


@rol(CAJA)
@requiere('inventario')
def compra(request):
    """Compra de varios insumos a la vez (una factura del proveedor). Opcional: anotar el gasto en Egresos."""
    insumos = {i.pk: i for i in Insumo.objects.filter(activo=True)}
    turno = caja_abierta()
    lineas, errores = [], []
    pid = request.POST.get('proveedor') or request.GET.get('proveedor', '')
    proveedor = Proveedor.objects.filter(pk=pid).first() if pid.isdigit() else None
    comprobante = request.POST.get('comprobante', '').strip()[:40]
    egreso = request.POST.get('egreso') == 'on'
    metodo = request.POST.get('metodo', Egreso.Metodo.CAJA)
    if request.method == 'POST':
        for n, (i, c, p) in enumerate(zip(request.POST.getlist('insumo'), request.POST.getlist('cantidad'), request.POST.getlist('costo')), 1):
            if not (i or c or p):
                continue
            insumo, cantidad, costo = insumos.get(int(i)) if i.isdigit() else None, numero(c), numero(p)
            if not insumo:
                errores.append(f'Fila {n}: elige el insumo.')
            elif cantidad is None or cantidad <= 0:
                errores.append(f'Fila {n} ({insumo.nombre}): la cantidad debe ser mayor a 0.')
            elif costo is not None and costo < 0:
                errores.append(f'Fila {n} ({insumo.nombre}): el costo no puede ser negativo.')
            else:
                lineas.append((insumo, cantidad.quantize(Decimal('0.001')), costo.quantize(Decimal('0.01')) if costo is not None else None))
        if not lineas and not errores:
            errores.append('Agrega al menos un insumo.')
        if len({x[0].pk for x in lineas}) < len(lineas):
            errores.append('Un insumo aparece en dos filas: júntalas en una.')
        total = sum((c * (p or 0) for _, c, p in lineas), Decimal(0)).quantize(Decimal('0.01'))
        if egreso and not errores:
            if metodo not in Egreso.Metodo.values:
                errores.append('Elige cómo se pagó.')
            elif total <= 0:
                errores.append('Para anotar el gasto en Egresos, pon el costo de los insumos.')
            elif metodo == Egreso.Metodo.CAJA:
                disponible = turno.resumen()['efectivo_esperado'] if turno else 0
                if not turno:
                    errores.append('Para pagar con el efectivo de la caja, primero hay que abrir la caja.')
                elif total > disponible:
                    errores.append(f'En la caja solo hay {disponible:.2f} en efectivo y la compra suma {total:.2f}.')
        if not errores:
            nombre = proveedor.nombre if proveedor else ''
            nota = ' · '.join(x for x in ('Compra', nombre, comprobante and f'N° {comprobante}') if x)
            with transaction.atomic():
                for insumo, cantidad, costo in lineas:
                    mover(insumo, cantidad, Tipo.COMPRA, usuario=request.user, costo_unitario=costo, nota=nota, proveedor=proveedor)
                if egreso:
                    Egreso.objects.create(
                        categoria=Egreso.Categoria.INSUMOS, monto=total, metodo=metodo, proveedor=nombre[:100], comprobante=comprobante,
                        descripcion=('Compra: ' + ', '.join(i.nombre for i, _, _ in lineas))[:200],
                        turno=turno if metodo == Egreso.Metodo.CAJA else None, registrado_por=request.user)
            messages.success(request, f'Compra registrada: {len(lineas)} insumo(s)' + (f', {total:.2f} anotado en Egresos.' if egreso else '.'))
            return redirect('inventario')
    # Filas iniciales: lo que vuelve con error, o la lista de compras sugerida (?lista=1), o una vacía.
    filas = [(x[0].pk, fmt(x[1]), fmt(x[2]) if x[2] is not None else '') for x in lineas]
    if request.method == 'GET' and request.GET.get('lista'):
        filas = [(i.pk, fmt(s), fmt(i.costo) if i.costo else '') for i, s in sugeridos()
                 if not proveedor or i.proveedor_id == proveedor.pk]
    elif request.method == 'GET' and request.GET.get('insumo', '').isdigit():
        filas = [(int(request.GET['insumo']), '', '')]
    return render(request, 'restaurante/inventario/compra.html', {
        'insumos': insumos.values(), 'filas': filas or [('', '', '')], 'errores': errores, 'turno': turno,
        'proveedor': proveedor, 'proveedores': Proveedor.objects.filter(activo=True), 'comprobante': comprobante, 'egreso': egreso if request.method == 'POST' else True, 'metodo': metodo,
        'metodos': Egreso.Metodo.choices,
    })


@rol(CAJA)
@requiere('inventario')
def conteo(request):
    """Conteo físico de todo el inventario: lo que se escribe queda como stock; lo vacío no se toca."""
    insumos = con_stock()
    for i in insumos:
        i.contado = request.POST.get(f'c{i.pk}', '')
    if request.method == 'POST':
        malos, cambios = [], []
        for i in insumos:
            texto = i.contado
            contado = numero(texto)
            if texto.strip() and (contado is None or contado < 0):
                malos.append(i.nombre)
            elif contado is not None:
                cambios.append((i, contado.quantize(Decimal('0.001'))))
        if malos:
            messages.error(request, 'Revisa las cantidades de: ' + ', '.join(malos) + '.')
        else:
            nota = ('Conteo físico · ' + request.POST.get('nota', '').strip())[:150].rstrip(' ·')
            ajustes, valor = 0, Decimal(0)
            with transaction.atomic():
                for i, contado in cambios:
                    m = ajustar(i, contado, usuario=request.user, nota=nota)
                    if m:
                        ajustes += 1
                        valor += m.cantidad * i.costo
            if ajustes:
                messages.success(request, f'Conteo guardado: {ajustes} insumo(s) ajustados. Diferencia en valor: {valor:+.2f}.')
            else:
                messages.info(request, f'Conteo guardado: {len(cambios)} insumo(s) revisados, todo coincide con el sistema.')
            return redirect('inventario')
    return render(request, 'restaurante/inventario/conteo.html', {'insumos': insumos})


def sugeridos():
    """Insumos en o bajo su mínimo y cuánto comprar para llegar al doble del mínimo."""
    return [(i, i.ex.minimo * 2 - i.ex.cantidad) for i in con_stock() if i.ex.minimo > 0 and i.ex.cantidad <= i.ex.minimo]


@rol(CAJA)
@requiere('inventario')
def lista_compras(request):
    filas = [(i, s, (s * i.costo).quantize(Decimal('0.01'))) for i, s in sugeridos()]
    conf = Configuracion.actual()
    grupos = {}
    for f in filas:
        grupos.setdefault(f[0].proveedor, []).append(f)
    por_proveedor = []
    for prov, fs in sorted(grupos.items(), key=lambda g: (g[0] is None, g[0].nombre if g[0] else '')):
        wa = ''
        if prov and prov.telefono:
            texto = '\n'.join([f'Hola{" " + prov.contacto if prov.contacto else ""}, de {conf.nombre} quisiera pedir:']
                              + [f'• {fmt(s)} {i.unidad} de {i.nombre}' for i, s, _ in fs] + ['Gracias.'])
            wa = f'{whatsapp(prov.telefono, conf.codigo_pais)}?text={quote(texto)}'
        por_proveedor.append((prov, fs, sum((f[2] for f in fs), Decimal(0)), wa))
    return render(request, 'restaurante/inventario/lista_compras.html', {
        'filas': filas, 'grupos': por_proveedor, 'total': sum((f[2] for f in filas), Decimal(0)),
        'sin_minimo': Existencia.objects.filter(insumo__activo=True, minimo=0).count() + (
            Insumo.objects.filter(activo=True).exclude(pk__in=Existencia.objects.values('insumo')).count()),
    })


@solo_admin
@requiere('inventario')
def insumo_form(request, pk=None):
    insumo = get_object_or_404(Insumo, pk=pk) if pk else None
    ex = Existencia.objects.filter(insumo=insumo).first() if insumo else None
    form = InsumoForm(request.POST or None, instance=insumo, initial={'minimo': ex.minimo if ex else 0, **({'tipo': request.GET['tipo']} if request.GET.get('tipo') else {})})
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            insumo = form.save()
            ex = existencia(insumo)
            ex.minimo = form.cleaned_data['minimo'] or 0
            ex.save(update_fields=['minimo'])
            plato = form.guardar_venta(insumo)
        messages.success(request, f'Insumo {insumo.nombre} guardado.' + (f' En la carta: {plato.nombre} a {plato.precio:.2f}.' if plato else ''))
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
    lineas = list(plato.receta.select_related('insumo').order_by('solo_llevar', 'insumo__nombre'))
    costo = sum((x.costo for x in lineas if not x.solo_llevar), 0)
    return render(request, 'restaurante/inventario/receta.html', {
        'plato': plato, 'lineas': lineas, 'form': form, 'costo': costo,
        'costo_llevar': sum((x.costo for x in lineas if x.solo_llevar), 0),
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


# --- Proveedores ----------------------------------------------------------

@rol(CAJA)
@requiere('inventario')
def proveedores(request):
    lista = list(Proveedor.objects.all())
    ultimas = {}
    for m in Movimiento.objects.filter(tipo=Tipo.COMPRA, proveedor__isnull=False).order_by('-creado').values('proveedor', 'creado'):
        ultimas.setdefault(m['proveedor'], m['creado'])
    for p in lista:
        p.ultima = ultimas.get(p.pk)
    return render(request, 'restaurante/inventario/proveedores.html', {'proveedores': lista, 'rubros': Proveedor.Rubro.choices})


@solo_admin
@requiere('inventario')
def proveedor_form(request, pk=None):
    obj = get_object_or_404(Proveedor, pk=pk) if pk else None
    form = ProveedorForm(request.POST or None, instance=obj)
    if request.method == 'POST' and form.is_valid():
        p = form.save()
        messages.success(request, f'Proveedor {p.nombre} guardado.')
        return redirect('proveedor', p.pk)
    return render(request, 'restaurante/inventario/proveedor_form.html', {'form': form, 'obj': obj})


@rol(CAJA)
@requiere('inventario')
def proveedor(request, pk):
    """Ficha del proveedor: qué se le compra, a qué precio y cuándo (historial de compras de esta sucursal)."""
    prov = get_object_or_404(Proveedor, pk=pk)
    compras = list(Movimiento.objects.filter(proveedor=prov, tipo=Tipo.COMPRA).select_related('insumo', 'usuario')[:200])
    for m in compras:
        m.total = (m.cantidad * m.costo_unitario).quantize(Decimal('0.01')) if m.costo_unitario is not None else None
    desde = timezone.now() - timedelta(days=30)
    return render(request, 'restaurante/inventario/proveedor.html', {
        'prov': prov, 'compras': compras, 'insumos': con_stock(Insumo.objects.filter(proveedor=prov, activo=True)),
        'gasto_mes': sum((m.total or 0 for m in compras if m.creado >= desde), Decimal(0)),
    })
