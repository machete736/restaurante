"""Facturación (plan Avanzado): datos SIAT de la sucursal, emitir al cobrar, ver/imprimir, anular y reenviar."""
import segno
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .. import siat
from ..forms import FiltroFechasForm
from ..forms.facturacion import AnularFacturaForm, ClienteFacturaForm, DatosFacturacionForm
from ..models import Catalogo, DatosFacturacion, EventoSignificativo, Factura, Pago
from .comun import CAJA, es_admin, requiere, rol, solo_admin

MOTIVOS_BASE = [('1', 'Factura mal emitida'), ('2', 'Nota de crédito-débito mal emitida'), ('3', 'Datos de emisión incorrectos'),
                ('4', 'Factura o nota devuelta')]


def datos_de(sucursal):
    """Datos de facturación si la sucursal puede facturar (plan + configuración completa); si no, None."""
    if not sucursal or not sucursal.plan.facturacion:
        return None
    d = DatosFacturacion.objects.filter(sucursal=sucursal).first()
    return d if d and d.listo else None


def cliente_factura(request):
    """Lee la sección 'Factura' del formulario de cobro: (cliente o None, form)."""
    if not datos_de(request.sucursal):
        return None, None
    form = ClienteFacturaForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        return form.cliente(), form
    return None, form


def facturar(request, pago, cliente, usuario=None):
    """Emite la factura del pago. Nunca bloquea el cobro: si falla, avisa y el cobro queda con su recibo."""
    try:
        f = siat.emitir(pago, cliente, usuario or request.user)
    except siat.SiatError as e:
        messages.error(request, f'Se cobró, pero no se pudo facturar: {e} Puedes facturarlo desde el recibo.')
        return None
    if f.estado == Factura.Estado.RECHAZADA:
        messages.error(request, f'El SIN rechazó la factura {f.numero}: {f.mensajes}')
    elif f.estado == Factura.Estado.PENDIENTE:
        messages.warning(request, f'Factura {f.numero} guardada sin conexión con el SIN; reenvíala desde Facturas.')
    return f


def destino_tras_cobro(pago, factura, volver=''):
    """Recibo (o factura) del cobro. Solo el QR se imprime solo: en efectivo/tarjeta la cajera pulsa Imprimir."""
    url = reverse('factura', args=[factura.pk]) if factura else reverse('recibo', args=[pago.pk])
    query = ('imprimir=1' if pago.metodo == 'qr' else '') + volver
    return f"{url}?{query.lstrip('&')}" if query else url


@solo_admin
@requiere('facturacion')
def configurar(request):
    datos, _ = DatosFacturacion.objects.get_or_create(sucursal=request.sucursal, defaults={'razon_social': request.sucursal.empresa.nombre})
    form = DatosFacturacionForm(request.POST or None, instance=datos)
    accion = request.POST.get('accion')
    if request.method == 'POST' and not accion and form.is_valid():
        form.save()
        messages.success(request, 'Datos de facturación guardados.')
        return redirect('facturacion_configurar')
    if request.method == 'POST' and accion:
        try:
            if accion == 'probar':
                ok, msg = siat.verificar_comunicacion(datos)
                (messages.success if ok else messages.warning)(request, 'Conexión con el SIN correcta.' if ok else f'El SIN respondió: {msg}')
            elif accion == 'cufd':
                siat.obtener_cuis(datos)
                c = siat.cufd_vigente(datos)
                messages.success(request, f'CUIS y CUFD obtenidos. El CUFD vence {timezone.localtime(c.vence):%d/%m %H:%M}.')
            elif accion == 'sincronizar':
                r = siat.sincronizar(datos)
                messages.success(request, 'Catálogos sincronizados: ' + ', '.join(f'{Catalogo.Tipo(t).label} {n}' for t, n in r.items()))
        except siat.SiatError as e:
            messages.error(request, str(e))
        return redirect('facturacion_configurar')
    actividades = Catalogo.objects.filter(tipo=Catalogo.Tipo.ACTIVIDAD)
    productos = Catalogo.objects.filter(tipo=Catalogo.Tipo.PRODUCTO, actividad=datos.actividad_economica) if datos.actividad_economica else []
    return render(request, 'restaurante/facturacion/configurar.html', {
        'form': form, 'datos': datos, 'actividades': actividades, 'productos': productos,
        'n_catalogos': Catalogo.objects.count(),
    })


@rol(CAJA)
@requiere('facturacion')
def lista(request):
    filtro = FiltroFechasForm(request.GET or None)
    desde, hasta = filtro.rango()
    facturas = Factura.objects.filter(fecha_emision__date__range=(desde, hasta)).select_related('pago')
    estado = request.GET.get('estado', '')
    if estado in Factura.Estado.values:
        facturas = facturas.filter(estado=estado)
    facturas = list(facturas)
    vigentes = [f for f in facturas if f.estado != Factura.Estado.ANULADA]
    return render(request, 'restaurante/facturacion/lista.html', {
        'facturas': facturas, 'filtro': filtro, 'desde': desde, 'hasta': hasta, 'estado': estado, 'estados': Factura.Estado.choices,
        'total': sum((f.monto for f in vigentes), 0), 'n_pendientes': Factura.objects.filter(estado=Factura.Estado.PENDIENTE).count(),
        'eventos': EventoSignificativo.objects.exclude(estado=EventoSignificativo.Estado.CERRADO).prefetch_related('facturas'),
    })


@rol(CAJA)
@requiere('facturacion')
def ver(request, pk):
    factura = get_object_or_404(Factura.objects.select_related('pago__pedido', 'emitida_por'), pk=pk)
    datos = DatosFacturacion.objects.filter(sucursal=request.sucursal).first()
    qr = segno.make(siat.url_qr(datos, factura), error='m').svg_inline(scale=3, border=0) if datos else ''
    motivos = list(Catalogo.objects.filter(tipo=Catalogo.Tipo.MOTIVO).values_list('codigo', 'descripcion')) or MOTIVOS_BASE
    return render(request, 'restaurante/facturacion/factura.html', {
        'factura': factura, 'datos': datos, 'qr': qr, 'items': [(c, d, q, p, q * p) for c, d, q, p, _ in siat.lineas_de(factura.pago)],
        'literal': siat.literal(factura.monto), 'leyenda_ley': siat.LEYENDA_LEY, 'leyenda_linea': siat.LEYENDA_LINEA,
        'imprimir': 'imprimir' in request.GET, 'volver': 'venta' if request.GET.get('volver') == 'venta' else 'caja',
        'anular_form': AnularFacturaForm(motivos=motivos) if es_admin(request.user) else None,
    })


@rol(CAJA)
@requiere('facturacion')
@require_POST
def facturar_pago(request, pk):
    """Facturar un cobro ya hecho (desde el recibo)."""
    pago = get_object_or_404(Pago, pk=pk)
    if hasattr(pago, 'factura'):
        return redirect('factura', pago.factura.pk)
    cliente, form = cliente_factura(request)
    if not cliente:
        messages.error(request, 'Revisa los datos de la factura (marca "Emitir factura" y el documento del cliente).')
        return redirect('recibo', pk)
    f = facturar(request, pago, cliente)
    return redirect(f"{reverse('factura', args=[f.pk])}?imprimir=1" if f else reverse('recibo', args=[pk]))


@solo_admin
@requiere('facturacion')
@require_POST
def anular(request, pk):
    factura = get_object_or_404(Factura, pk=pk)
    motivos = list(Catalogo.objects.filter(tipo=Catalogo.Tipo.MOTIVO).values_list('codigo', 'descripcion')) or MOTIVOS_BASE
    form = AnularFacturaForm(request.POST, motivos=motivos)
    if form.is_valid():
        try:
            siat.anular(factura, form.cleaned_data['motivo'], form.cleaned_data['detalle'] or dict(motivos)[form.cleaned_data['motivo']])
            messages.success(request, f'Factura {factura.numero} anulada.')
        except siat.SiatError as e:
            messages.error(request, str(e))
    return redirect('factura', pk)


@rol(CAJA)
@requiere('facturacion')
@require_POST
def enviar_contingencia(request):
    """Envía al SIN las facturas emitidas sin conexión (evento significativo + paquete + validación)."""
    datos = datos_de(request.sucursal)
    if datos is None or datos.practica:
        return redirect('facturas')
    try:
        messages.success(request, siat.enviar_contingencia(datos))
    except siat.SiatError as e:
        messages.error(request, f'{e} Las facturas siguen guardadas; vuelve a intentar.')
    volver = request.POST.get('volver', '')
    return redirect('factura', int(volver)) if volver.isdigit() else redirect('facturas')
