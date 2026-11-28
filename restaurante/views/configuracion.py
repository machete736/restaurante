"""Configuración del restaurante (solo administrador)."""
from django.contrib import messages
from django.shortcuts import redirect, render

from ..forms import ConfiguracionForm
from ..models import Configuracion
from .comun import solo_admin

COLORES = ['#e8590c', '#1971c2', '#2f9e44', '#c2255c', '#7048e8', '#0c8599']  # sugerencias rápidas


@solo_admin
def configuracion(request):
    conf = Configuracion.actual()
    form = ConfiguracionForm(request.POST or None, request.FILES or None, instance=conf)
    if request.method == 'POST':
        if request.POST.get('quitar_logo') and conf.logo:
            conf.logo.delete(save=True)
            messages.info(request, 'Logo quitado.')
            return redirect('configuracion')
        if form.is_valid():
            form.save()
            messages.success(request, 'Configuración guardada.')
            return redirect('configuracion')
    return render(request, 'restaurante/configuracion/configuracion.html', {'form': form, 'colores': COLORES})
