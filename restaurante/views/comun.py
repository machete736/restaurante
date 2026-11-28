"""Roles, permisos y utilidades compartidas por todas las pantallas."""
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render

from ..models import Pedido, PedidoItem, Turno

MESERO, COCINA, CAJA = 'Mesero', 'Cocina', 'Caja'
ABIERTO, CERRADO, ANULADO = Pedido.Estado.ABIERTO, Pedido.Estado.PAGADO, Pedido.Estado.CANCELADO
Item = PedidoItem.Estado


def roles_de(user):
    if user.is_staff:  # Administrador: ve y opera todo
        return {MESERO, COCINA, CAJA}
    return set(user.groups.values_list('name', flat=True))


def rol(*grupos):
    def decorador(vista):
        @wraps(vista)
        @login_required
        def envoltura(request, *args, **kwargs):
            if not roles_de(request.user) & set(grupos):
                raise PermissionDenied
            return vista(request, *args, **kwargs)
        return envoltura
    return decorador


def solo_admin(vista):
    @wraps(vista)
    @login_required
    def envoltura(request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied
        return vista(request, *args, **kwargs)
    return envoltura


def caja_abierta():
    """El turno de caja abierto (hay una sola caja: todos los cajeros cobran en ella)."""
    return Turno.abierta()


def puede_cerrar(user, turno):
    return bool(turno) and (turno.cajero_id == user.pk or user.is_staff)


def guardar(request, form, plantilla, destino, mensaje, contexto=None):
    """Patrón común de alta/edición: valida, guarda y vuelve al listado."""
    if request.method == 'POST' and form.is_valid():
        obj = form.save()
        messages.success(request, mensaje.format(obj=obj))
        return redirect(destino)
    return render(request, plantilla, {'form': form, **(contexto or {})})


@login_required
def inicio(request):
    if request.user.is_staff:
        return redirect('dashboard')
    roles = roles_de(request.user)
    for grupo, destino in [(MESERO, 'mesas'), (CAJA, 'caja'), (COCINA, 'cocina')]:
        if grupo in roles:
            return redirect(destino)
    raise PermissionDenied
