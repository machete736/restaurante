"""Gestión de usuarios y roles de la sucursal (administrador; crear/editar depende del plan o del permiso que da el dueño del SaaS)."""
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, render

from ..forms import UsuarioForm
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
