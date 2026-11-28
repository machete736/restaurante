"""Gestión de la carta: platos con foto y categorías (administrador)."""
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from ..forms import CategoriaForm, PlatoForm
from ..models import Categoria, Plato
from .comun import guardar, solo_admin


@solo_admin
def platos(request):
    return render(request, 'restaurante/carta/platos.html', {
        'categorias': Categoria.objects.prefetch_related('platos'),
        'categoria_form': CategoriaForm(),
    })


@solo_admin
def plato_form(request, pk=None):
    p = get_object_or_404(Plato, pk=pk) if pk else None
    form = PlatoForm(request.POST or None, request.FILES or None, instance=p)
    return guardar(request, form, 'restaurante/carta/plato_form.html', 'platos_gestion', '{obj} guardado.', {'obj': p})


@solo_admin
@require_POST
def plato_disponible(request, pk):
    plato = get_object_or_404(Plato, pk=pk)
    plato.disponible = not plato.disponible
    plato.save(update_fields=['disponible'])
    return redirect('platos_gestion')


@solo_admin
@require_POST
def categoria_crear(request):
    form = CategoriaForm(request.POST)
    if form.is_valid():
        form.save()
        messages.success(request, f'Categoría {form.instance.nombre} creada.')
    else:
        errores = ' '.join(e for errs in form.errors.values() for e in errs)
        messages.error(request, f'No se pudo crear la categoría: {errores}')
    return redirect('platos_gestion')
