from .forms import AbrirTurnoForm
from .models import Configuracion, sucursales_de
from .views.comun import CAJA, caja_abierta, roles_de


MENU = {  # url_name -> grupo del menú lateral que se abre en esa página
    'plataforma': ['plataforma', 'empresa_nueva', 'empresa_editar', 'sucursal_nueva', 'sucursal_editar', 'planes', 'plan_editar'],
    'ventas': ['venta', 'caja', 'cobrar', 'recibo', 'cerrar_turno', 'corte', 'qr_esperar', 'facturas', 'factura'],
    'salon': ['mesas', 'pedido', 'nuevo_pedido', 'entregas', 'repartidores', 'repartidor_nuevo', 'repartidor_editar', 'reservas', 'reserva_nueva', 'reserva_editar', 'cocina', 'comanda'],
    'stock': ['inventario', 'insumo_nuevo', 'insumo_editar', 'kardex', 'inventario_compra', 'inventario_conteo', 'lista_compras', 'proveedores', 'proveedor', 'proveedor_nuevo', 'proveedor_editar', 'egresos'],
    'admin': ['reportes', 'platos_gestion', 'plato_nuevo', 'plato_editar', 'receta', 'mesas_gestion', 'mesa_nueva', 'mesa_editar',
              'usuarios', 'usuario_nuevo', 'usuario_editar', 'turnos'],
    'config': ['configuracion', 'qr_configurar', 'facturacion_configurar'],
}
GRUPO_DE = {nombre: grupo for grupo, nombres in MENU.items() for nombre in nombres}


def restaurante(request):
    conf = Configuracion.actual()
    sucursal = getattr(request, 'sucursal', None)
    contexto = {'conf': conf, 'roles': set(), 'sucursal': sucursal, 'plan_suc': sucursal.plan if sucursal else None}
    contexto['menu_grupo'] = GRUPO_DE.get(getattr(request.resolver_match, 'url_name', None))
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
