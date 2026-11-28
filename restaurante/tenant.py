"""Multi-tenant: cada consulta ve solo los datos de la sucursal activa.

El middleware activa la sucursal del usuario en cada request (contextvar). Los modelos de una sucursal
usan el manager `PorSucursal` (o una subclase), que filtra solo; al crear, el campo `sucursal` toma por
defecto la sucursal activa. Fuera de un request (shell, migraciones) no hay filtro.
"""
from contextlib import contextmanager
from contextvars import ContextVar

from django.db import models

_actual = ContextVar('sucursal_actual', default=None)
NINGUNA = 'ninguna'  # usuario con sesión pero sin sucursal: no ve nada


def actual():
    """La sucursal activa, o None."""
    s = _actual.get()
    return None if s is NINGUNA else s


def activar(sucursal):
    """Activa una sucursal (o NINGUNA / None) y devuelve el token para `desactivar`."""
    return _actual.set(sucursal)


def desactivar(token):
    _actual.reset(token)


@contextmanager
def en_sucursal(sucursal):
    token = activar(sucursal)
    try:
        yield sucursal
    finally:
        desactivar(token)


def sucursal_actual_id():
    """Default del campo `sucursal`: la sucursal activa al crear el registro."""
    s = actual()
    return s.pk if s else None


def empresa_actual_id():
    s = actual()
    return s.empresa_id if s else None


class PorSucursal(models.Manager):
    """Manager que filtra por la sucursal activa. `ruta` es el campo (o camino) hasta el id."""

    ruta = 'sucursal_id'
    por_empresa = False

    def get_queryset(self):
        qs = super().get_queryset()
        s = _actual.get()
        if s is None:
            return qs
        if s is NINGUNA:
            return qs.none()
        return qs.filter(**{self.ruta: s.empresa_id if self.por_empresa else s.pk})


class PorPedido(PorSucursal):
    ruta = 'pedido__sucursal_id'


class PorEmpresa(PorSucursal):
    ruta = 'empresa_id'
    por_empresa = True


class PorCategoria(PorSucursal):
    ruta = 'categoria__empresa_id'
    por_empresa = True
