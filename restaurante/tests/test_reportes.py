import shutil
import tempfile
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image

from ..models import Configuracion, Egreso, Pedido, PedidoItem
from .base import Base


def imagen(formato='PNG'):
    buf = BytesIO()
    Image.new('RGBA' if formato == 'PNG' else 'RGB', (900, 600), 'blue').save(buf, formato)
    return buf.getvalue()


class ConfiguracionTests(Base):
    def test_solo_administrador(self):
        self.usuario('Caja')
        self.assertEqual(self.client.get(reverse('configuracion')).status_code, 403)
        self.assertEqual(self.client.get(reverse('reportes')).status_code, 403)

    def test_cambiar_nombre_moneda_colores_y_logo(self):
        self.admin()
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        with override_settings(MEDIA_ROOT=media):
            r = self.client.post(reverse('configuracion'), {
                'nombre': 'La Cabaña', 'moneda': 'S/', 'color_principal': '#1971c2', 'color_lateral': '#0b2545',
                'ciudad': 'Santa Cruz', 'direccion': 'Calle 1', 'telefono': '3333333', 'nit': '123',
                'mensaje_recibo': 'Vuelva pronto', 'cocina_alerta': '5', 'cocina_demora': '12', 'modo_cocina': 'ticket', 'codigo_pais': '51',
                'logo': SimpleUploadedFile('logo.png', imagen(), 'image/png'),
            })
            self.assertRedirects(r, reverse('configuracion'))
            conf = Configuracion.actual()
            self.assertEqual((conf.nombre, conf.moneda, conf.ciudad), ('La Cabaña', 'S/', 'Santa Cruz'))
            self.assertTrue(conf.logo.name.endswith('.png'))
            pagina = self.client.get(reverse('mesas')).content.decode()
        self.assertIn('La Cabaña', pagina)
        self.assertIn('--marca: #1971c2', pagina)
        self.assertNotIn('Admin avanzado', pagina)

    def test_color_invalido_y_minutos_de_cocina(self):
        self.admin()
        r = self.client.post(reverse('configuracion'), {
            'nombre': 'X', 'moneda': 'Bs', 'color_principal': 'rojo', 'color_lateral': '#000000', 'ciudad': 'LP',
            'mensaje_recibo': 'Gracias', 'cocina_alerta': '20', 'cocina_demora': '10', 'modo_cocina': 'sistema', 'codigo_pais': '591',
        })
        self.assertEqual(set(r.context['form'].errors), {'color_principal', 'cocina_demora'})

    def test_moneda_en_los_precios(self):
        conf = Configuracion.actual()
        conf.moneda = 'USD'
        conf.save()
        self.usuario('Mesero')
        pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=pedido, plato=self.lomo)
        self.assertContains(self.client.get(reverse('pedido', args=[pedido.pk])), 'USD 32,50')


class ReportesTests(Base):
    def setUp(self):
        super().setUp()
        self.admin()
        pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=pedido, plato=self.lomo, cantidad=2)
        PedidoItem.objects.create(pedido=pedido, plato=self.chicha, para_llevar=True)
        self.client.post(reverse('cobrar', args=[pedido.pk]), {
            'metodo_pago': 'efectivo', 'items': list(pedido.items.values_list('pk', flat=True)), 'liberar': 'on',
        })
        self.client.post(reverse('egresos'), {'categoria': 'gas', 'monto': '23', 'metodo': 'caja', 'descripcion': '1 garrafa'})

    def test_totales_del_periodo(self):
        r = self.client.get(reverse('reportes'), {'periodo': 'hoy'})
        self.assertEqual(r.context['ventas'], Decimal('73.00'))
        self.assertEqual(r.context['egresos_total'], Decimal('23.00'))
        self.assertEqual(r.context['utilidad'], Decimal('50.00'))
        self.assertEqual((r.context['unidades'], r.context['unidades_llevar']), (3, 1))
        self.assertEqual(r.context['platos'][0]['etiqueta'], 'Silpancho')

    def test_periodo_sin_datos(self):
        r = self.client.get(reverse('reportes'), {'periodo': 'rango', 'desde': '2020-01-01', 'hasta': '2020-01-31'})
        self.assertEqual(r.context['ventas'], 0)

    def test_exportar_csv_para_excel(self):
        for tipo in ['ventas', 'platos', 'egresos']:
            r = self.client.get(reverse('reportes'), {'periodo': 'hoy', 'exportar': tipo})
            self.assertEqual(r['Content-Type'], 'text/csv; charset=utf-8')
            contenido = r.content.decode('utf-8-sig')
            self.assertIn(';', contenido.splitlines()[0])
        self.assertIn('73,00', self.client.get(reverse('reportes'), {'periodo': 'hoy', 'exportar': 'ventas'}).content.decode('utf-8-sig'))


class EgresosDetalleTests(Base):
    def test_adelanto_con_proveedor_comprobante_y_foto(self):
        self.usuario('Caja')
        empleado = self.miembro(User.objects.create_user('pepe', first_name='Pepe'))
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        with override_settings(MEDIA_ROOT=media):
            self.client.post(reverse('egresos'), {
                'categoria': 'adelanto', 'monto': '100', 'metodo': 'qr', 'empleado': empleado.pk, 'descripcion': 'Adelanto',
                'fecha': '2026-10-01', 'proveedor': '', 'comprobante': 'R-15',
                'foto': SimpleUploadedFile('c.jpg', imagen('JPEG'), 'image/jpeg'),
            })
            e = Egreso.objects.get()
        self.assertEqual((e.categoria, e.empleado, e.comprobante, str(e.fecha), e.de_caja), ('adelanto', empleado, 'R-15', '2026-10-01', False))
        self.assertTrue(e.foto.name.endswith('.jpg'))
        self.assertIsNone(e.turno)  # no sale de la caja

    def test_filtrar_por_tipo_y_exportar(self):
        self.usuario('Caja')
        for cat, monto in [('gas', '20'), ('insumos', '50'), ('insumos', '30')]:
            self.client.post(reverse('egresos'), {'categoria': cat, 'monto': monto, 'metodo': 'efectivo', 'descripcion': 'x'})
        r = self.client.get(reverse('egresos'), {'periodo': 'hoy', 'categoria': 'insumos'})
        self.assertEqual(r.context['total'], Decimal('80.00'))
        csv = self.client.get(reverse('egresos'), {'periodo': 'hoy', 'exportar': '1'}).content.decode('utf-8-sig')
        self.assertEqual(len(csv.strip().splitlines()), 4)
