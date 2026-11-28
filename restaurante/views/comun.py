"""Roles, permisos y utilidades compartidas por todas las pantallas."""
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render

from .. import tenant
from ..models import Pedido, PedidoItem, Turno

MESERO, COCINA, CAJA, ADMIN = 'Mesero', 'Cocina', 'Caja', 'Administrador'
TODOS = {MESERO, COCINA, CAJA, ADMIN}
ABIERTO, CERRADO, ANULADO = Pedido.Estado.ABIERTO, Pedido.Estado.PAGADO, Pedido.Estado.CANCELADO
Item = PedidoItem.Estado


def roles_de(user):
    """Roles del usuario en la sucursal activa. Administrador, dueño de la empresa y dueño del SaaS: todos."""
    s = tenant.actual()
    if not user.is_authenticated or s is None:
        return set()
    cache = getattr(user, '_roles', None)
    if cache and cache[0] == s.pk:
        return cache[1]
    perfil = getattr(user, 'perfil', None)
    grupos = set(user.groups.values_list('name', flat=True))
    if user.is_superuser or (perfil and perfil.dueno and perfil.empresa_id == s.empresa_id) or ADMIN in grupos:
        roles = set(TODOS)
    else:
        roles = grupos & TODOS
    user._roles = (s.pk, roles)
    return roles


def es_admin(user):
    return ADMIN in roles_de(user)


def sin_sucursal(request):
    """Sesión iniciada pero sin sucursal activa: elegir una (o el panel, para el dueño del SaaS)."""
    if request.user.is_superuser:
        return redirect('plataforma')
    return redirect('elegir_sucursal')


def rol(*grupos):
    def decorador(vista):
        @wraps(vista)
        @login_required
        def envoltura(request, *args, **kwargs):
            if request.sucursal is None:
                return sin_sucursal(request)
            if not roles_de(request.user) & set(grupos):
                raise PermissionDenied
            return vista(request, *args, **kwargs)
        return envoltura
    return decorador


def solo_admin(vista):
    @wraps(vista)
    @login_required
    def envoltura(request, *args, **kwargs):
        if request.sucursal is None:
            return sin_sucursal(request)
        if not es_admin(request.user):
            raise PermissionDenied
        return vista(request, *args, **kwargs)
    return envoltura


def requiere(funcion):
    """La pantalla solo existe si el plan de la sucursal la incluye (mesas, inventario, facturacion...).
    Va debajo de @rol / @solo_admin, que ya exigen una sucursal activa."""
    def decorador(vista):
        @wraps(vista)
        def envoltura(request, *args, **kwargs):
            if request.sucursal is not None and not getattr(request.sucursal.plan, funcion):
                return plan_no_incluye(request, funcion)
            return vista(request, *args, **kwargs)
        return envoltura
    return decorador


FUNCIONES = {
    'mesas': 'Mesas, meseros, cocina, delivery y reservas',
    'inventario': 'Inventario y recetas',
    'reportes_avanzados': 'Reportes avanzados',
    'facturacion': 'Facturación en línea (SIN)',
}


def plan_no_incluye(request, funcion):
    from ..models import Plan
    planes = Plan.objects.filter(**{funcion: True})
    return render(request, 'restaurante/plan_no_incluye.html', {
        'funcion': FUNCIONES.get(funcion, funcion), 'plan': request.sucursal.plan, 'planes': planes,
    }, status=403)


def caja_abierta():
    """El turno de caja abierto (hay una sola caja: todos los cajeros cobran en ella)."""
    return Turno.abierta()


def puede_cerrar(user, turno):
    return bool(turno) and (turno.cajero_id == user.pk or es_admin(user))


def guardar(request, form, plantilla, destino, mensaje, contexto=None):
    """Patrón común de alta/edición: valida, guarda y vuelve al listado."""
    if request.method == 'POST' and form.is_valid():
        obj = form.save()
        messages.success(request, mensaje.format(obj=obj))
        return redirect(destino)
    return render(request, plantilla, {'form': form, **(contexto or {})})


@login_required
def inicio(request):
    if request.sucursal is None:
        return sin_sucursal(request)
    if es_admin(request.user):
        return redirect('dashboard')
    roles = roles_de(request.user)
    if not request.sucursal.plan.mesas:  # plan sin salón ni cocina: la cajera vende en mostrador
        return redirect('venta') if CAJA in roles else render(request, 'restaurante/plan_no_incluye.html', {
            'funcion': FUNCIONES['mesas'], 'plan': request.sucursal.plan, 'planes': []}, status=403)
    for grupo, destino in [(MESERO, 'mesas'), (CAJA, 'caja'), (COCINA, 'cocina')]:
        if grupo in roles:
            return redirect(destino)
    raise PermissionDenied
