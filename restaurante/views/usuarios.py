"""Gestión de usuarios y roles (administrador)."""
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, render

from ..forms import UsuarioForm
from .comun import guardar, solo_admin


@solo_admin
def lista(request):
    usuarios = list(User.objects.prefetch_related('groups').order_by('-is_active', 'first_name', 'username'))
    for u in usuarios:
        grupos = [g.name for g in u.groups.all()]
        u.rol = 'Administrador' if u.is_staff else (', '.join(grupos) or 'Sin rol')
        u.rol_clase = 'Administrador' if u.is_staff else (grupos[0] if grupos else 'Sin')
    return render(request, 'restaurante/usuarios/lista.html', {'usuarios': usuarios})


@solo_admin
def formulario(request, pk=None):
    u = get_object_or_404(User, pk=pk) if pk else None
    if u and u.is_superuser and not request.user.is_superuser:
        raise PermissionDenied
    form = UsuarioForm(request.POST or None, instance=u, editor=request.user)
    return guardar(request, form, 'restaurante/usuarios/form.html', 'usuarios', 'Usuario {obj.username} guardado.', {'obj': u})
