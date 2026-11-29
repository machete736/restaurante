"""Pagos QR automáticos: pantalla de espera (consulta el correo cada pocos segundos), confirmar a mano,
cancelar, y la configuración del Gmail de la sucursal."""
import imaplib
import random
from decimal import Decimal

from django.contrib import messages
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from ..cobros import CobroError, cobrar_pedido, vender
from ..forms.qr import CuentaCorreoForm
from ..models import CobroQR, CorreoLeido, CuentaCorreo, MetodoPago
from .comun import CAJA, caja_abierta, rol, solo_admin

Estado = CobroQR.Estado


def qr_automatico(sucursal):
    """La cuenta de correo si la sucursal verifica los QR leyendo el correo; si no, None (cobro QR normal)."""
    cuenta = CuentaCorreo.objects.filter(sucursal=sucursal).first()
    return cuenta if cuenta and cuenta.configurada else None


def crear_cobro_qr(request, monto, datos):
    usados = set(CobroQR.objects.filter(estado=Estado.ESPERANDO).values_list('codigo', flat=True))
    codigo = next(c for c in (str(random.randint(100, 999)) for _ in range(1000)) if c not in usados)
    return CobroQR.objects.create(monto=monto, codigo=codigo, datos=datos, creado_por=request.user)


def finalizar(cobro, aviso=None, usuario=None):
    """Confirma el cobro: registra el Pago igual que un cobro normal. Devuelve (pago, error)."""
    turno = caja_abierta()
    if not turno:
        return None, 'La caja está cerrada: ábrela y confirma el pago a mano.'
    with transaction.atomic():
        cobro = CobroQR.objects.select_for_update().get(pk=cobro.pk)
        if cobro.estado != Estado.ESPERANDO:
            return cobro.pago, None if cobro.pago else 'Este cobro fue cancelado.'
        d = cobro.datos
        try:
            if d['tipo'] == 'pedido':
                pago = cobrar_pedido(d['pedido'], d['items'], MetodoPago.QR, Decimal(d['costo_envio']), None, d['liberar'],
                                     cobro.creado_por, turno, total_esperado=cobro.monto)
            else:
                pago = vender([(pid, c, Decimal(pr)) for pid, c, pr in d['lineas']], MetodoPago.QR, None, d['cliente'],
                              d['cocina'], cobro.creado_por, turno, llevar=d.get('llevar', False))
        except CobroError as e:
            return None, str(e)
        cobro.estado, cobro.pago, cobro.confirmado_en = Estado.CONFIRMADO, pago, timezone.now()
        cobro.automatico, cobro.confirmado_por = usuario is None, usuario
        cobro.save()
        if aviso is not None:
            CorreoLeido.objects.filter(pk=aviso.pk, cobro__isnull=True).update(cobro=cobro)
    if d.get('factura'):  # pidió factura al cobrar: se emite ahora que el pago está confirmado
        from .. import siat
        try:
            siat.emitir(pago, d['factura'], cobro.creado_por)
        except siat.SiatError:
            pass  # el cobro vale igual; se factura desde el recibo
    return pago, None


def recibo_url(cobro):
    volver = '&volver=venta' if cobro.datos.get('tipo') == 'venta' else ''
    factura = getattr(cobro.pago, 'factura', None) if cobro.pago_id else None
    if factura:
        return f"{reverse('factura', args=[factura.pk])}?imprimir=1{volver}"
    return f"{reverse('recibo', args=[cobro.pago_id])}?imprimir=1{volver}"


def volver_url(cobro):
    return reverse('venta') if cobro.datos.get('tipo') == 'venta' else reverse('cobrar', args=[cobro.datos['pedido']])


@rol(CAJA)
def esperar(request, pk):
    cobro = get_object_or_404(CobroQR, pk=pk)
    if cobro.estado == Estado.CONFIRMADO:
        return redirect(recibo_url(cobro))
    cuenta = CuentaCorreo.objects.filter(sucursal=request.sucursal).first()
    return render(request, 'restaurante/qr/esperar.html', {
        'cobro': cobro, 'cuenta': cuenta, 'volver': volver_url(cobro),
        'restante': max(int((cobro.vence - timezone.now()).total_seconds()), 0),
    })


@rol(CAJA)
def estado(request, pk):
    """Consulta de la pantalla de espera: lee el correo (como mucho cada 5 s) y responde cómo va el cobro."""
    from ..pagos_qr import revisar
    cobro = get_object_or_404(CobroQR, pk=pk)
    if cobro.estado == Estado.ESPERANDO:
        revisar(request.sucursal)
        cobro.refresh_from_db()
    cuenta = CuentaCorreo.objects.filter(sucursal=request.sucursal).first()
    sin_asignar = []
    if cobro.estado == Estado.ESPERANDO:
        # Avisos con este monto que no se pudieron asignar solos (dos cobros iguales, sin código en la glosa).
        avisos = CorreoLeido.objects.filter(cobro__isnull=True, monto=cobro.monto, recibido__gte=cobro.creado - timezone.timedelta(minutes=2))
        if cuenta and cuenta.exigir_firma:
            avisos = avisos.filter(firma_ok=True)
        sin_asignar = [{'id': a.pk, 'pagador': a.pagador or 'Sin nombre', 'glosa': a.glosa,
                        'hora': timezone.localtime(a.recibido).strftime('%H:%M')} for a in avisos[:5]]
    return JsonResponse({
        'estado': cobro.estado,
        'recibo': recibo_url(cobro) if cobro.estado == Estado.CONFIRMADO else None,
        'automatico': cobro.automatico,
        'restante': max(int((cobro.vence - timezone.now()).total_seconds()), 0),
        'sin_asignar': sin_asignar,
        'error': cuenta.ultimo_error if cuenta else '',
    })


@rol(CAJA)
@require_POST
def confirmar(request, pk):
    """Confirmar a mano (la cajera vio el pago en su celular) o eligiendo un aviso que llegó sin asignar."""
    cobro = get_object_or_404(CobroQR, pk=pk)
    aviso = None
    if request.POST.get('aviso', '').isdigit():
        aviso = get_object_or_404(CorreoLeido, pk=request.POST['aviso'], cobro__isnull=True, monto=cobro.monto)
    pago, error = finalizar(cobro, aviso=aviso, usuario=request.user)
    if error:
        messages.error(request, error)
        return redirect('qr_esperar', pk) if cobro.estado == Estado.ESPERANDO else redirect(volver_url(cobro))
    cobro.refresh_from_db()
    return redirect(recibo_url(cobro))


@rol(CAJA)
@require_POST
def cancelar(request, pk):
    cobro = get_object_or_404(CobroQR, pk=pk)
    if CobroQR.objects.filter(pk=pk, estado=Estado.ESPERANDO).update(estado=Estado.CANCELADO):
        messages.info(request, 'Cobro QR cancelado. Puedes cobrar con otro método.')
    return redirect(volver_url(cobro))


@solo_admin
def configurar(request):
    cuenta, _ = CuentaCorreo.objects.get_or_create(sucursal=request.sucursal)
    form = CuentaCorreoForm(request.POST or None, request.FILES or None, instance=cuenta)
    prueba, error = None, ''
    if request.method == 'POST' and form.is_valid():
        cuenta = form.save()
        if 'probar' in request.POST:
            from ..pagos_qr import probar
            try:
                prueba = probar(cuenta)
            except imaplib.IMAP4.error:
                error = 'Gmail rechazó el ingreso: revisa el correo y la contraseña de aplicación (no la contraseña normal).'
            except OSError as e:
                error = f'No se pudo conectar con {cuenta.servidor}: {e}'
        else:
            messages.success(request, 'Pagos QR guardados.' + ('' if cuenta.configurada or not cuenta.activo else
                             ' Falta el correo, la contraseña de aplicación o los remitentes: por ahora los QR se confirman a mano.'))
            return redirect('qr_configurar')
    recientes = CorreoLeido.objects.select_related('cobro')[:20]
    return render(request, 'restaurante/qr/configurar.html', {
        'form': form, 'cuenta': cuenta, 'prueba': prueba, 'error': error, 'recientes': recientes,
        'cobros': CobroQR.objects.select_related('confirmado_por', 'creado_por')[:20],
    })
