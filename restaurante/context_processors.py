from .forms import AbrirTurnoForm
from .models import Configuracion, sucursales_de
from .views.comun import CAJA, caja_abierta, roles_de


def restaurante(request):
    conf = Configuracion.actual()
    sucursal = getattr(request, 'sucursal', None)
    contexto = {'conf': conf, 'roles': set(), 'sucursal': sucursal, 'plan_suc': sucursal.plan if sucursal else None}
    if not request.user.is_authenticated:
        return contexto
    contexto['roles'] = roles = roles_de(request.user)
    # Selector de sucursal en la barra (dueño con varias sucursales; el dueño del SaaS va por su panel).
    if not request.user.is_superuser:
        contexto['otras_sucursales'] = [s for s in sucursales_de(request.user) if s != contexto['sucursal']]
    # Recién iniciada la sesión (ver signals.py): si es cajero sin caja abierta, se le ofrece abrirla.
    if contexto['sucursal'] and request.session.pop('pedir_caja', False) and CAJA in roles and not caja_abierta():
        contexto['abrir_caja_form'] = AbrirTurnoForm()
    return contexto
