"""Freno a quien prueba contraseñas en el login de cada restaurante."""
from django.contrib.auth.models import Group, User
from django.core.cache import cache

from .base import Base


class IntentosTests(Base):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        u = self.miembro(User.objects.create_user('ana', password='x'), dueno=True)
        u.groups.add(Group.objects.get(name='Administrador'))

    def probar(self, clave, usuario='ana', ip='200.1.1.1'):
        return self.client.post(f'/{self.empresa.slug}/', {'username': usuario, 'password': clave},
                                HTTP_X_FORWARDED_FOR=f'1.2.3.4, {ip}')

    def test_cinco_fallos_bloquean_aunque_la_clave_sea_buena(self):
        for _ in range(5):
            self.assertEqual(self.probar('mala').status_code, 200)
        r = self.probar('x')
        self.assertContains(r, 'Demasiados intentos')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_otra_conexion_no_queda_bloqueada(self):
        for _ in range(5):
            self.probar('mala')
        self.assertEqual(self.probar('x', ip='200.9.9.9').status_code, 302)

    def test_entrar_bien_limpia_los_fallos(self):
        for _ in range(4):
            self.probar('mala')
        self.assertEqual(self.probar('x').status_code, 302)
        self.client.logout()
        for _ in range(4):
            self.probar('mala')
        self.assertEqual(self.probar('x').status_code, 302)

    def test_muchos_usuarios_desde_una_conexion(self):
        for i in range(20):
            self.probar('mala', usuario=f'u{i}')
        self.assertContains(self.probar('x'), 'Demasiados intentos')
