"""Gestión de usuarios y roles de la sucursal (administrador; crear/editar depende del plan o del permiso que da el dueño del SaaS)."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from ..forms import UsuarioForm
from ..models import CobroQR, Egreso, Factura, Movimiento, Pago, Pedido, Turno
from .comun import ADMIN, guardar, solo_admin


def puede_gestionar(request):
    return request.user.is_superuser or request.sucursal.crea_usuarios


@solo_admin
def lista(request):
    s = request.sucursal
    usuarios = list(s.usuarios().prefetch_related('groups').order_by('-is_active', 'first_name', 'username'))
    for u in usuarios:
        grupos = [g.name for g in u.groups.all()]
        u.rol = ADMIN if ADMIN in grupos else (', '.join(grupos) or 'Sin rol')
        u.rol_clase = ADMIN if ADMIN in grupos else (grupos[0] if grupos else 'Sin')
    return render(request, 'restaurante/usuarios/lista.html', {
        'usuarios': usuarios, 'puede_gestionar': puede_gestionar(request), 'cupo': s.cupo_usuarios(), 'plan': s.plan,
        'activos': sum(u.is_active for u in usuarios),
    })


@solo_admin
def formulario(request, pk=None):
    if not puede_gestionar(request):
        raise PermissionDenied
    u = get_object_or_404(request.sucursal.usuarios(), pk=pk) if pk else None
    form = UsuarioForm(request.POST or None, instance=u, editor=request.user, sucursal=request.sucursal)
    return guardar(request, form, 'restaurante/usuarios/form.html', 'usuarios', 'Usuario {obj.username} guardado.', {'obj': u})


def tiene_historial(u):
    """¿Aparece en cobros, pedidos, cajas, egresos, inventario o facturas? (de cualquier sucursal)"""
    return any(m._base_manager.filter(**{campo: u}).exists() for m, campo in [
        (Pago, 'cobrado_por'), (Pedido, 'mesero'), (Turno, 'cajero'), (Egreso, 'registrado_por'), (Egreso, 'empleado'),
        (Movimiento, 'usuario'), (Factura, 'emitida_por'), (CobroQR, 'creado_por')])


@solo_admin
@require_POST
def eliminar(request, pk):
    """Elimina al usuario. Si tiene historial se desactiva (para no perder quién cobró o atendió);
    si también trabaja en otra sucursal, solo se lo quita de esta."""
    if not puede_gestionar(request):
        raise PermissionDenied
    u = get_object_or_404(request.sucursal.usuarios(), pk=pk)
    nombre = u.get_full_name() or u.username
    if u.pk == request.user.pk:
        messages.error(request, 'No puedes eliminarte a ti mismo.')
    elif u.perfil.sucursales.count() > 1:
        u.perfil.sucursales.remove(request.sucursal)
        messages.success(request, f'{nombre} ya no trabaja en esta sucursal (sigue en las otras).')
    elif tiene_historial(u):
        u.is_active = False
        u.save(update_fields=['is_active'])
        messages.info(request, f'{nombre} tiene cobros o pedidos registrados: se desactivó (ya no puede entrar) para conservar el historial.')
    else:
        u.delete()
        messages.success(request, f'{nombre} eliminado.')
    return redirect('usuarios')
