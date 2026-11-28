"""Reservas de mesa: agenda por día, alta/edición y llegada del cliente."""
from datetime import time, timedelta

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from ..forms import ReservaForm
from ..models import Pedido, Reserva
from .comun import ABIERTO, CAJA, MESERO, requiere, rol


@rol(MESERO, CAJA)
@requiere('mesas')
def agenda(request):
    dia = parse_date(request.GET.get('dia', '')) or timezone.localdate()
    reservas = list(Reserva.objects.filter(fecha=dia).select_related('mesa', 'creado_por'))
    semana = [dia + timedelta(days=n) for n in range(-3, 4)]
    cuenta = {f: 0 for f in semana}
    for f in Reserva.objects.filter(fecha__in=semana, estado__in=Reserva.ACTIVAS).values_list('fecha', flat=True):
        cuenta[f] += 1
    return render(request, 'restaurante/reservas/agenda.html', {
        'dia': dia, 'hoy': timezone.localdate(), 'reservas': reservas,
        'semana': [(f, cuenta[f]) for f in semana],
        'activas': [r for r in reservas if r.estado in Reserva.ACTIVAS],
        'personas': sum(r.personas for r in reservas if r.estado in Reserva.ACTIVAS),
        'anterior': dia - timedelta(days=1), 'siguiente': dia + timedelta(days=1),
    })


@rol(MESERO, CAJA)
@requiere('mesas')
def formulario(request, pk=None):
    reserva = get_object_or_404(Reserva, pk=pk) if pk else None
    inicial = {'fecha': request.GET.get('dia')} if request.GET.get('dia') else None
    form = ReservaForm(request.POST or None, instance=reserva, initial=inicial)
    if request.method == 'POST' and form.is_valid():
        r = form.save(commit=False)
        if not r.pk:
            r.creado_por = request.user
        r.save()
        messages.success(request, f'Reserva guardada: {r}')
        return redirect(f"{reverse('reservas')}?dia={r.fecha:%Y-%m-%d}")
    return render(request, 'restaurante/reservas/form.html', {'form': form, 'obj': reserva})


@rol(MESERO, CAJA)
@require_POST
@requiere('mesas')
def cambiar_estado(request, pk):
    reserva = get_object_or_404(Reserva.objects.select_related('mesa'), pk=pk)
    nuevo = request.POST.get('estado')
    if nuevo not in Reserva.Estado.values:
        return redirect('reservas')
    reserva.estado = nuevo
    reserva.save(update_fields=['estado'])
    if nuevo == Reserva.Estado.LLEGO and reserva.mesa:
        pedido, creado = Pedido.objects.get_or_create(
            mesa=reserva.mesa, estado=ABIERTO, defaults={'mesero': request.user, 'notas': f'Reserva de {reserva.cliente}'},
        )
        messages.success(request, f'{reserva.cliente} llegó. Se abrió la {reserva.mesa}.' if creado
                         else f'{reserva.cliente} llegó. La {reserva.mesa} ya tenía un pedido abierto.')
        return redirect('pedido', pedido.pk)
    messages.info(request, f'Reserva de {reserva.cliente}: {reserva.get_estado_display().lower()}.')
    return redirect(f"{reverse('reservas')}?dia={reserva.fecha:%Y-%m-%d}")


def proximas_por_mesa(horas=2):
    """{mesa_id: reserva} de reservas activas de hoy desde hace 30 min hasta dentro de `horas`."""
    ahora = timezone.localtime()
    inicio, fin = ahora - timedelta(minutes=30), ahora + timedelta(hours=horas)
    desde = inicio.time() if inicio.date() == ahora.date() else time.min
    hasta = fin.time() if fin.date() == ahora.date() else time.max
    qs = Reserva.objects.filter(fecha=ahora.date(), estado__in=Reserva.ACTIVAS, mesa__isnull=False, hora__range=(desde, hasta))
    return {r.mesa_id: r for r in qs.order_by('-hora')}  # la más próxima queda al final y gana
