"""Entrada al sistema: login de cada empresa (/<slug>/), salir y elegir sucursal."""
from django import forms
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.views import LoginView
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .. import intentos
from ..middleware import SESION
from ..models import Configuracion, Empresa, sucursales_de


class IngresoForm(AuthenticationForm):
    """Login que rechaza empresas suspendidas y, en /<slug>/, usuarios de otra empresa."""

    empresa = None

    def clean(self):
        # Freno contra quien prueba contraseñas (ver intentos.py).
        usuario = self.data.get('username', '')
        if self.request is not None and intentos.bloqueado(self.request, usuario):
            raise forms.ValidationError(f'Demasiados intentos fallidos. Espera {intentos.MINUTOS} minutos y vuelve a probar.',
                                        code='bloqueado')
        try:
            datos = super().clean()
        except forms.ValidationError:
            if self.request is not None:
                intentos.fallo(self.request, usuario)
            raise
        if self.request is not None:
            intentos.acierto(self.request, usuario)
        return datos

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        perfil = getattr(user, 'perfil', None)
        if perfil and not perfil.empresa.activa:
            raise forms.ValidationError('La cuenta de tu empresa está suspendida. Comunícate con el proveedor del sistema.', code='suspendida')
        if self.empresa and not user.is_superuser and (perfil is None or perfil.empresa_id != self.empresa.pk):
            raise self.get_invalid_login_error()


class Ingreso(LoginView):
    form_class = IngresoForm
    empresa = None

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.empresa = self.empresa
        return form

    def form_valid(self, form):
        respuesta = super().form_valid(form)
        perfil = getattr(form.get_user(), 'perfil', None)
        if perfil:
            self.request.session['empresa_slug'] = perfil.empresa.slug
        return respuesta


def ingreso_empresa(request, slug):
    """tusistema.com/<slug>/: login con el nombre, logo y colores de la empresa."""
    empresa = get_object_or_404(Empresa, slug=slug)
    if request.user.is_authenticated and request.method == 'GET':
        return redirect('inicio')
    sucursal = empresa.sucursales.order_by('pk').first()
    conf = Configuracion.objects.filter(sucursal=sucursal).first() if sucursal else None
    conf = conf or Configuracion(nombre=empresa.nombre)
    return Ingreso.as_view(empresa=empresa, extra_context={'conf': conf, 'empresa': empresa})(request)


@require_POST
def salir(request):
    slug = request.session.get('empresa_slug')
    logout(request)
    return redirect('ingreso_empresa', slug=slug) if slug and Empresa.objects.filter(slug=slug).exists() else redirect('login')


@login_required
def elegir_sucursal(request):
    sucursales = list(sucursales_de(request.user))
    if request.method == 'POST':
        elegida = next((s for s in sucursales if str(s.pk) == request.POST.get('sucursal')), None)
        if elegida:
            request.session[SESION] = elegida.pk
            messages.success(request, f'Trabajando en {elegida.nombre}.')
            return redirect('inicio')
    if request.user.is_superuser:
        return redirect('plataforma')
    confs = {c.sucursal_id: c for c in Configuracion.objects.filter(sucursal__in=sucursales)}
    for s in sucursales:
        s.conf = confs.get(s.pk)
    return render(request, 'restaurante/acceso/elegir_sucursal.html', {'sucursales': sucursales})


@require_POST
@login_required
def cambiar_sucursal(request):
    """Selector de la barra superior: cambia de sucursal sin cerrar sesión."""
    s = sucursales_de(request.user).filter(pk=request.POST.get('sucursal') if str(request.POST.get('sucursal', '')).isdigit() else None).first()
    if s:
        request.session[SESION] = s.pk
        messages.success(request, f'Ahora estás en {s}.')
    return redirect('inicio')
