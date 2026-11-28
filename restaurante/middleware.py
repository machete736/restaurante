"""Activa la sucursal del usuario en cada request (ver tenant.py)."""
from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect

from . import tenant
from .models import sucursales_de

SESION = 'sucursal_id'


def sucursal_de_sesion(request):
    """La sucursal en la que trabaja el usuario: la elegida (si aún puede entrar) o la única que tiene."""
    permitidas = sucursales_de(request.user)
    elegida = request.session.get(SESION)
    if elegida:
        s = permitidas.filter(pk=elegida).first()
        if s:
            return s
        request.session.pop(SESION, None)
    if not request.user.is_superuser:
        unicas = list(permitidas[:2])
        if len(unicas) == 1:
            request.session[SESION] = unicas[0].pk
            return unicas[0]
    return None


class SucursalMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.sucursal = None
        valor = None
        user = request.user
        if user.is_authenticated:
            perfil = getattr(user, 'perfil', None)
            if not user.is_superuser and perfil and not perfil.empresa.activa:
                logout(request)
                messages.error(request, 'La cuenta de tu empresa está suspendida. Comunícate con el proveedor del sistema.')
                return redirect('login')
            request.sucursal = sucursal_de_sesion(request)
            # Superusuario sin sucursal elegida: sin filtro (panel /plataforma/ y /admin/); las pantallas del
            # restaurante igual le piden elegir una (ver views.comun). Cualquier otro usuario sin sucursal no ve nada.
            valor = request.sucursal or (None if user.is_superuser else tenant.NINGUNA)
        token = tenant.activar(valor)
        try:
            return self.get_response(request)
        finally:
            tenant.desactivar(token)
