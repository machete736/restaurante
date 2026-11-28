"""Prueba de humo: ninguna pantalla ni botón debe responder con error 500, con ningún rol ni dato raro."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.urls import reverse
from django.utils import timezone

from ..models import Configuracion, Egreso, Pago, Pedido, PedidoItem, Reserva, Turno
from ..urls import urlpatterns
from .base import Base

Item = PedidoItem.Estado


class HumoTests(Base):
    def setUp(self):
        super().setUp()
        self.admin_u = self.crear_admin('jefe')
        self.turno = Turno.objects.create(cajero=self.admin_u, monto_inicial=100)
        self.mesa_p = Pedido.objects.create(mesa=self.mesa, mesero=self.admin_u)
        self.item = PedidoItem.objects.create(pedido=self.mesa_p, plato=self.lomo, estado=Item.EN_COCINA, enviado_en=timezone.now())
        self.delivery = Pedido.objects.create(tipo=Pedido.Tipo.DELIVERY, cliente='Ana', telefono='71234567', direccion='Calle 1',
                                              ubicacion='-16.5001, -68.1501', hora_entrega='13:00')
        PedidoItem.objects.create(pedido=self.delivery, plato=self.chicha, estado=Item.LISTO)
        self.pago = Pago.objects.create(pedido=self.delivery, turno=self.turno, metodo='efectivo', monto=Decimal('8'),
                                        recibido=Decimal('10'), cobrado_por=self.admin_u)
        self.reserva = Reserva.objects.create(cliente='Rojas', fecha=timezone.localdate(), hora='21:00', personas=2, mesa=self.mesa)
        self.egreso = Egreso.objects.create(categoria='gas', descripcion='x', monto=5, turno=self.turno, registrado_por=self.admin_u)
        self.pks = {
            'pk': {'pedido': self.mesa_p.pk, 'recibo': self.pago.pk, 'corte': self.turno.pk, 'reserva_editar': self.reserva.pk,
                   'reserva_estado': self.reserva.pk, 'egreso_borrar': self.egreso.pk, 'usuario_editar': self.admin_u.pk,
                   'mesa_editar': self.mesa.pk, 'plato_editar': self.lomo.pk, 'plato_disponible': self.lomo.pk,
                   'quitar_item': self.item.pk, 'cambiar_cantidad': self.item.pk},
            'mesa_id': self.mesa.pk,
            'empresa_pk': self.empresa.pk,
            'plato_pk': self.lomo.pk,
        }

    def urls(self):
        return [p for p in urlpatterns if p.name]

    def url_de(self, p):
        params = p.pattern.converters
        kwargs = {}
        for nombre in params:
            kwargs[nombre] = self.pks.get(nombre, {}).get(p.name, self.mesa_p.pk) if nombre == 'pk' else self.pks[nombre]
        return reverse(p.name, kwargs=kwargs)

    def test_ninguna_pantalla_da_error_500(self):
        usuarios = {'admin': self.admin_u, 'dueño SaaS': User.objects.create_superuser('saas', password='x')}
        for rol in ['Mesero', 'Cocina', 'Caja']:
            u = self.miembro(User.objects.create_user(rol.lower(), password='x'))
            u.groups.add(Group.objects.get(name=rol))
            usuarios[rol] = u
        patrones = self.urls()
        self.assertGreater(len(patrones), 40)
        for nombre, u in usuarios.items():
            self.client.force_login(u)
            for p in patrones:
                url = self.url_de(p)
                for metodo in ('get', 'post'):
                    r = getattr(self.client, metodo)(url, {'items': 'x', 'delta': 'z', 'mesa': '999999', 'estado': 'raro', 'metodo_pago': '??'})
                    self.assertLess(r.status_code, 500, f'{metodo.upper()} {url} como {nombre} -> {r.status_code}')

    def test_reportes_y_egresos_con_fechas_raras(self):
        self.client.force_login(self.admin_u)
        for params in [{'periodo': 'rango', 'desde': '2026-13-45', 'hasta': 'x'}, {'periodo': 'rango', 'desde': '2030-01-01', 'hasta': '2020-01-01'},
                       {'periodo': '???'}, {'dia': 'no-es-fecha'}, {'empleado': 'abc', 'categoria': 'no'}]:
            for url in ['reportes', 'egresos', 'reservas']:
                r = self.client.get(reverse(url), params)
                self.assertEqual(r.status_code, 200, f'{url} {params}')

    def test_rango_muy_largo_agrupa_por_mes(self):
        self.client.force_login(self.admin_u)
        hoy = timezone.localdate()
        r = self.client.get(reverse('reportes'), {'periodo': 'rango', 'desde': str(hoy - timedelta(days=400)), 'hasta': str(hoy)})
        self.assertFalse(r.context['por_dia'])

    def test_configuracion_inicial_sin_fila(self):
        Configuracion.objects.all().delete()
        self.client.force_login(self.admin_u)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)


class RegresionTests(Base):
    """Un test por cada error encontrado en la revisión."""

    def test_mover_mesa_con_texto_no_se_cae(self):
        self.usuario('Mesero')
        pedido = Pedido.objects.create(mesa=self.mesa)
        self.assertEqual(self.client.post(reverse('mover_mesa', args=[pedido.pk]), {'mesa': 'abc'}).status_code, 404)

    def test_listo_en_cocina_con_ids_raros_no_se_cae(self):
        self.usuario('Cocina')
        pedido = Pedido.objects.create(mesa=self.mesa)
        self.assertEqual(self.client.post(reverse('marcar_listo', args=[pedido.pk]), {'items': ['x', '1; drop']}).status_code, 302)

    def test_para_llevar_sin_enviar_es_nuevo(self):
        p = Pedido.objects.create(tipo=Pedido.Tipo.LLEVAR, cliente='Juan')
        PedidoItem.objects.create(pedido=p, plato=self.lomo)  # pendiente: cocina aún no lo tiene
        self.assertEqual(Pedido.objects.get(pk=p.pk).etapa, 'nuevo')

    def test_enlace_dentro_del_texto_de_whatsapp(self):
        p = Pedido(ubicacion='Mi ubicación: https://maps.app.goo.gl/AbC123 gracias')
        self.assertEqual(p.enlace_ubicacion, 'https://maps.app.goo.gl/AbC123')

    def test_csv_no_ejecuta_formulas_en_excel(self):
        admin = self.admin()
        Egreso.objects.create(categoria='otro', descripcion='=HYPERLINK("http://malo")', monto=1, metodo='efectivo', registrado_por=admin)
        csv = self.client.get(reverse('egresos'), {'periodo': 'hoy', 'exportar': '1'}).content.decode('utf-8-sig')
        self.assertIn('"\'=HYPERLINK', csv)  # empieza con comilla: Excel lo muestra como texto

    def test_corte_muestra_cuanto_cobro_cada_uno(self):
        ana = self.usuario('Caja')
        turno = Turno.abierta()
        beto = User.objects.create_user('beto', first_name='Beto')
        for quien, monto in [(ana, 10), (beto, 25), (beto, 5)]:
            Pago.objects.create(pedido=Pedido.objects.create(tipo=Pedido.Tipo.LLEVAR), turno=turno, metodo='efectivo',
                                monto=Decimal(monto), cobrado_por=quien)
        self.assertEqual(turno.resumen()['por_cajero'], [('Beto', Decimal('30')), ('Caja', Decimal('10'))])
