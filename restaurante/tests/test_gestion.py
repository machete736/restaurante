import shutil
import tempfile
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image

from ..models import Mesa, Pedido, PedidoItem, Plato
from .base import Base

Item = PedidoItem.Estado


class RolesTests(Base):
    def test_sin_sesion_redirige_a_login(self):
        r = self.client.get(reverse('mesas'))
        self.assertRedirects(r, f"{reverse('login')}?next={reverse('mesas')}")

    def test_mesero_no_entra_a_caja_ni_cocina(self):
        self.usuario('Mesero')
        self.assertEqual(self.client.get(reverse('caja')).status_code, 403)
        self.assertEqual(self.client.get(reverse('cocina')).status_code, 403)

    def test_inicio_lleva_a_la_pantalla_del_rol(self):
        self.usuario('Cocina')
        self.assertRedirects(self.client.get(reverse('inicio')), reverse('cocina'))

    def test_inicio_del_administrador_es_el_dashboard(self):
        self.admin()
        self.assertRedirects(self.client.get(reverse('inicio')), reverse('dashboard'))

    def test_pantallas_cargan(self):
        self.admin()
        pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=pedido, plato=self.lomo, estado=Item.EN_COCINA)
        for url in ['mesas', 'cocina', 'caja', 'dashboard', 'egresos', 'nuevo_pedido', 'cerrar_turno']:
            self.assertEqual(self.client.get(reverse(url)).status_code, 200, url)
        for url in ['pedido', 'cobrar']:
            self.assertEqual(self.client.get(reverse(url, args=[pedido.pk])).status_code, 200, url)


class GestionTests(Base):
    def test_solo_administrador(self):
        self.usuario('Caja')
        for url in ['usuarios', 'mesas_gestion', 'platos_gestion', 'turnos', 'dashboard']:
            self.assertEqual(self.client.get(reverse(url)).status_code, 403, url)

    def test_pantallas_de_gestion_cargan(self):
        self.admin()
        for url in ['usuarios', 'usuario_nuevo', 'mesas_gestion', 'mesa_nueva', 'platos_gestion', 'plato_nuevo', 'turnos']:
            self.assertEqual(self.client.get(reverse(url)).status_code, 200, url)
        self.assertEqual(self.client.get(reverse('plato_editar', args=[self.lomo.pk])).status_code, 200)

    def test_crear_usuario_con_rol(self):
        self.admin()
        self.client.post(reverse('usuario_nuevo'), {
            'username': 'maria', 'first_name': 'María', 'last_name': 'Quispe', 'is_active': 'on',
            'rol': 'Caja', 'password': 'ClaveSegura.2026',
        })
        u = User.objects.get(username='maria')
        self.assertEqual(list(u.groups.values_list('name', flat=True)), ['Caja'])
        self.assertTrue(u.check_password('ClaveSegura.2026'))
        self.assertFalse(u.is_staff)  # is_staff queda solo para el dueño del SaaS

    def test_nombre_de_persona_solo_letras(self):
        self.admin()
        r = self.client.post(reverse('usuario_nuevo'), {
            'username': 'pepe', 'first_name': 'Pepe3', 'last_name': 'Mamani', 'rol': 'Mesero', 'password': 'ClaveSegura.2026',
        })
        self.assertIn('first_name', r.context['form'].errors)

    def test_admin_no_se_quita_su_propio_rol(self):
        admin = self.admin()
        self.client.post(reverse('usuario_editar', args=[admin.pk]), {
            'username': 'admin', 'first_name': 'Ana', 'last_name': 'Paz', 'rol': 'Mesero', 'is_active': 'on',
        })
        admin.refresh_from_db()
        self.assertIn('Administrador', admin.groups.values_list('name', flat=True))

    def test_crear_mesa_y_marcar_plato_agotado(self):
        self.admin()
        self.client.post(reverse('mesa_nueva'), {'numero': '12', 'capacidad': '6', 'activa': 'on'})
        self.assertTrue(Mesa.objects.filter(numero=12, capacidad=6).exists())
        self.client.post(reverse('plato_disponible', args=[self.lomo.pk]))
        self.lomo.refresh_from_db()
        self.assertFalse(self.lomo.disponible)


class ImagenTests(Base):
    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)

    def foto(self, ancho, alto, formato='PNG'):
        buf = BytesIO()
        Image.new('RGB', (ancho, alto), 'red').save(buf, formato)
        return buf.getvalue()

    def test_foto_grande_se_reduce_a_jpeg_de_800(self):
        with override_settings(MEDIA_ROOT=self.media):
            self.lomo.imagen = SimpleUploadedFile('foto.png', self.foto(2400, 1600), content_type='image/png')
            self.lomo.save()
            self.lomo.refresh_from_db()
            self.assertTrue(self.lomo.imagen.name.endswith('.jpg'))
            with Image.open(self.lomo.imagen.path) as img:
                self.assertEqual(img.size, (800, 533))

    def test_crear_plato_con_foto_desde_la_pantalla(self):
        self.admin()
        with override_settings(MEDIA_ROOT=self.media):
            r = self.client.post(reverse('plato_nuevo'), {
                'nombre': 'Sopa de quinua', 'categoria': self.lomo.categoria_id, 'precio': '18.50',
                'descripcion': '', 'disponible': 'on',
                'imagen': SimpleUploadedFile('q.jpg', self.foto(1200, 900, 'JPEG'), 'image/jpeg'),
            })
            self.assertRedirects(r, reverse('platos_gestion'))
            plato = Plato.objects.get(nombre='Sopa de quinua')
            self.assertEqual(plato.precio, Decimal('18.50'))


class DashboardTests(Base):
    def test_ventas_egresos_y_mas_vendidos(self):
        admin = self.admin()
        pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=pedido, plato=self.lomo, cantidad=2)  # 65.00
        self.client.post(reverse('cobrar', args=[pedido.pk]), {
            'metodo_pago': 'qr', 'items': [i.pk for i in pedido.items.all()], 'liberar': 'on',
        })
        PedidoItem.objects.create(pedido=Pedido.objects.create(mesa=self.mesa), plato=self.chicha)  # sin cobrar: no cuenta
        self.client.post(reverse('egresos'), {'categoria': 'servicios', 'monto': '15', 'descripcion': 'Gas', 'metodo': 'efectivo'})
        r = self.client.get(reverse('dashboard'))
        self.assertEqual(r.context['ventas_hoy'], Decimal('65.00'))
        self.assertEqual(r.context['egresos_hoy'], Decimal('15.00'))
        self.assertEqual(r.context['neto_hoy'], Decimal('50.00'))
        self.assertEqual(r.context['top'][0]['etiqueta'], 'Silpancho')
        self.assertEqual([(f['etiqueta'], f['valor']) for f in r.context['por_metodo']], [('QR', Decimal('65.00'))])
        self.assertIn('Administrador', admin.groups.values_list('name', flat=True))
