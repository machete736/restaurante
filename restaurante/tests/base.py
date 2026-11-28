from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.test import TestCase

from .. import tenant
from ..models import Categoria, Empresa, Mesa, Perfil, Plan, Plato, Sucursal, Turno


class Base(TestCase):
    """Una empresa con su sucursal activa (plan Avanzado), carta mínima (Silpancho 32.50, Mocochinchi 8.00),
    una mesa y ayudantes para iniciar sesión por rol."""

    def setUp(self):
        self.empresa = Empresa.objects.create(nombre='Resto', slug='resto')
        self.sucursal = Sucursal.objects.create(empresa=self.empresa, nombre='Principal', plan=Plan.objects.get(nombre='Avanzado'))
        self.addCleanup(tenant.desactivar, tenant.activar(self.sucursal))
        cat = Categoria.objects.create(nombre='Fondos')
        self.lomo = Plato.objects.create(categoria=cat, nombre='Silpancho', precio=Decimal('32.50'))
        self.chicha = Plato.objects.create(categoria=cat, nombre='Mocochinchi', precio=Decimal('8.00'))
        self.mesa = Mesa.objects.create(numero=1)

    def miembro(self, u, sucursal=None, dueno=False):
        sucursal = sucursal or self.sucursal
        perfil, _ = Perfil.objects.get_or_create(usuario=u, defaults={'empresa': sucursal.empresa, 'dueno': dueno})
        perfil.sucursales.add(sucursal)
        return u

    def usuario(self, rol, turno=True):
        u = self.miembro(User.objects.create_user(rol.lower(), password='x', first_name=rol))
        u.groups.add(Group.objects.get(name=rol))
        if rol == 'Caja' and turno and not Turno.abierta():
            Turno.objects.create(cajero=u)
        self.client.force_login(u)
        return u

    def crear_admin(self, nombre='admin'):
        u = self.miembro(User.objects.create_user(nombre, password='x'))
        u.groups.add(Group.objects.get(name='Administrador'))
        return u

    def admin(self):
        u = self.crear_admin()
        if not Turno.abierta():
            Turno.objects.create(cajero=u)
        self.client.force_login(u)
        return u
