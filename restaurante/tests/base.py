from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.test import TestCase

from ..models import Categoria, Mesa, Plato, Turno


class Base(TestCase):
    """Carta mínima (Silpancho 32.50, Mocochinchi 8.00), una mesa y ayudantes para iniciar sesión por rol."""

    def setUp(self):
        cat = Categoria.objects.create(nombre='Fondos')
        self.lomo = Plato.objects.create(categoria=cat, nombre='Silpancho', precio=Decimal('32.50'))
        self.chicha = Plato.objects.create(categoria=cat, nombre='Mocochinchi', precio=Decimal('8.00'))
        self.mesa = Mesa.objects.create(numero=1)

    def usuario(self, rol, turno=True):
        u = User.objects.create_user(rol.lower(), password='x', first_name=rol)
        u.groups.add(Group.objects.get(name=rol))
        if rol == 'Caja' and turno and not Turno.abierta():
            Turno.objects.create(cajero=u)
        self.client.force_login(u)
        return u

    def admin(self):
        u = User.objects.create_superuser('admin', password='x')
        if not Turno.abierta():
            Turno.objects.create(cajero=u)
        self.client.force_login(u)
        return u
