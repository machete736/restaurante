"""Panel del dueño del SaaS (superusuario): empresas, sucursales, planes, suspender y entrar a una sucursal."""
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render

from ..forms.saas import EmpresaForm, NuevaEmpresaForm, PlanForm, SucursalForm
from ..middleware import SESION
from ..models import Empresa, Plan, Sucursal


def solo_plataforma(vista):
    @wraps(vista)
    @login_required
    def envoltura(request, *args, **kwargs):
        if not request.user.is_superuser:
            raise PermissionDenied
        return vista(request, *args, **kwargs)
    return envoltura


@solo_plataforma
def panel(request):
    activos = Count('perfiles__usuario', filter=Q(perfiles__usuario__is_active=True, perfiles__dueno=False), distinct=True)
    sucursales = Sucursal.objects.select_related('empresa', 'plan').annotate(usuarios=activos)
    empresas = {}
    for s in sucursales:
        empresas.setdefault(s.empresa, []).append(s)
    for e in Empresa.objects.filter(sucursales__isnull=True):
        empresas.setdefault(e, [])
    vigentes = [s for s in sucursales if s.disponible]
    return render(request, 'restaurante/plataforma/panel.html', {
        'empresas': sorted(empresas.items(), key=lambda x: x[0].nombre.lower()),
        'n_empresas': len(empresas), 'n_sucursales': len(vigentes),
        'mensual': sum((s.plan.precio for s in vigentes), 0),
        'por_plan': [(p, sum(1 for s in vigentes if s.plan_id == p.pk)) for p in Plan.objects.all()],
        'en_sucursal': request.sucursal,
    })


@solo_plataforma
def empresa_nueva(request):
    form = NuevaEmpresaForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        empresa = form.save()
        messages.success(request, f'Empresa {empresa} creada. Su dirección de ingreso es /{empresa.slug}/')
        return redirect('plataforma')
    return render(request, 'restaurante/plataforma/form.html', {'form': form, 'titulo': 'Nueva empresa'})


@solo_plataforma
def empresa_editar(request, pk):
    empresa = get_object_or_404(Empresa, pk=pk)
    form = EmpresaForm(request.POST or None, instance=empresa)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, f'Empresa {empresa} guardada.' + ('' if empresa.activa else ' Está SUSPENDIDA: nadie de ella puede entrar.'))
        return redirect('plataforma')
    return render(request, 'restaurante/plataforma/form.html', {'form': form, 'titulo': f'Editar {empresa}'})


@solo_plataforma
def sucursal_form(request, empresa_pk=None, pk=None):
    s = get_object_or_404(Sucursal.objects.select_related('empresa'), pk=pk) if pk else None
    empresa = s.empresa if s else get_object_or_404(Empresa, pk=empresa_pk)
    plan_antes = s.plan if s else None
    form = SucursalForm(request.POST or None, instance=s, empresa=empresa)
    if request.method == 'POST' and form.is_valid():
        s = form.save()
        msg = f'Sucursal {s.nombre} guardada.'
        if plan_antes and plan_antes != s.plan:
            msg = f'{s.nombre}: plan cambiado de {plan_antes} a {s.plan}.'
            cupo = s.plan.max_usuarios
            activos = s.usuarios().filter(is_active=True).count()
            if cupo is not None and activos > cupo:
                msg += f' Tiene {activos} usuarios activos y el plan permite {cupo}: entra a la sucursal y desactiva los que sobran.'
                messages.warning(request, msg)
                return redirect('plataforma')
        messages.success(request, msg)
        return redirect('plataforma')
    return render(request, 'restaurante/plataforma/form.html', {
        'form': form, 'titulo': f'Editar sucursal {s.nombre}' if s else f'Nueva sucursal de {empresa}'})


@solo_plataforma
def planes(request, pk=None):
    plan = get_object_or_404(Plan, pk=pk) if pk else None
    form = PlanForm(request.POST or None, instance=plan)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Plan guardado.')
        return redirect('planes')
    return render(request, 'restaurante/plataforma/planes.html', {'form': form, 'plan': plan, 'planes': Plan.objects.annotate(n=Count('sucursales'))})


@solo_plataforma
def salir_de_sucursal(request):
    request.session.pop(SESION, None)
    return redirect('plataforma')
