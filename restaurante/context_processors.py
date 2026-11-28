from .forms import AbrirTurnoForm
from .models import Configuracion
from .views.comun import CAJA, caja_abierta, roles_de


def restaurante(request):
    conf = Configuracion.actual()
    contexto = {'conf': conf, 'roles': set()}
    if not request.user.is_authenticated:
        return contexto
    contexto['roles'] = roles = roles_de(request.user)
    # Recién iniciada la sesión (ver signals.py): si es cajero sin caja abierta, se le ofrece abrirla.
    if request.session.pop('pedir_caja', False) and CAJA in roles and not caja_abierta():
        contexto['abrir_caja_form'] = AbrirTurnoForm()
    return contexto
