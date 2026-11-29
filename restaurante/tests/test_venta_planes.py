"""Venta rápida (mostrador) y qué pantallas incluye cada plan."""
from decimal import Decimal

from django.urls import reverse

from .. import tenant
from ..models import Categoria, Configuracion, Empresa, Pago, Pedido, PedidoItem, Plan, Plato, Sucursal
from .base import Base

Item = PedidoItem.Estado


class VentaRapidaTests(Base):
    def setUp(self):
        super().setUp()
        self.cajera = self.usuario('Caja')
        self.url = reverse('venta')

    def vender(self, lineas, **extra):
        return self.client.post(self.url, {'linea': lineas, 'metodo_pago': 'efectivo', **extra})

    def test_cobra_en_un_paso_y_efectivo_se_imprime_a_mano(self):
        r = self.vender([f'{self.lomo.pk}:2', f'{self.chicha.pk}:1'], monto_recibido='100', cliente='Ana')
        pago = Pago.objects.get()
        self.assertRedirects(r, reverse('recibo', args=[pago.pk]) + '?volver=venta')
        recibo = self.client.get(r.url)
        self.assertNotContains(recibo, 'window.print(), 300')
        self.assertContains(recibo, 'autofocus')
        pedido = pago.pedido
        self.assertEqual((pedido.tipo, pedido.estado, pedido.cliente), (Pedido.Tipo.MOSTRADOR, Pedido.Estado.PAGADO, 'Ana'))
        self.assertEqual((pago.monto, pago.vuelto, pago.cobrado_por), (Decimal('73.00'), Decimal('27.00'), self.cajera))
        self.assertEqual(sorted(pedido.items.values_list('cantidad', 'estado')), [(1, Item.ENTREGADO), (2, Item.ENTREGADO)])
        recibo = self.client.get(r.url)
        self.assertContains(recibo, '73,00')
        self.assertContains(recibo, reverse('venta'))  # al imprimir vuelve a la venta rápida

    def test_lo_que_va_a_cocina_aparece_en_cocina(self):
        self.vender([f'{self.lomo.pk}:1'], cocina='on')
        item = PedidoItem.objects.get()
        self.assertEqual(item.estado, Item.EN_COCINA)
        self.assertIsNotNone(item.enviado_en)

    def test_sin_cocina_no_imprime_comanda_aunque_el_modo_sea_ticket(self):
        conf = Configuracion.actual()
        conf.modo_cocina = Configuracion.ModoCocina.TICKET
        conf.save()
        self.vender([f'{self.chicha.pk}:1'])
        r = self.client.get(reverse('recibo', args=[Pago.objects.get().pk]))
        self.assertFalse(r.context['copia_cocina'])

    def test_misma_linea_repetida_se_suma(self):
        self.vender([f'{self.chicha.pk}:2', f'{self.chicha.pk}:3'])
        self.assertEqual(PedidoItem.objects.get().cantidad, 5)

    def test_rechaza_datos_raros(self):
        self.lomo.disponible = False
        self.lomo.save()
        otra = Sucursal.objects.create(empresa=Empresa.objects.create(nombre='Otra', slug='otra'), nombre='X', plan=Plan.objects.first())
        with tenant.en_sucursal(otra):
            ajeno = Plato.objects.create(categoria=Categoria.objects.create(nombre='C'), nombre='Ajeno', precio=1)
        for lineas in [[], [f'{self.lomo.pk}:1'], [f'{ajeno.pk}:1'], [f'{self.chicha.pk}:0'], [f'{self.chicha.pk}:100'], ['x:1', '1;drop:2']]:
            r = self.vender(lineas)
            self.assertEqual(r.status_code, 200, lineas)
        self.assertFalse(Pago.objects.exists())

    def test_recibido_menor_al_total(self):
        r = self.vender([f'{self.lomo.pk}:1'], monto_recibido='10')
        self.assertContains(r, 'menor al total')
        self.assertFalse(Pago.objects.exists())

    def test_sin_caja_abierta_no_vende(self):
        from ..models import Turno
        Turno.objects.update(cerrado_en='2026-01-01T00:00Z')
        self.assertContains(self.client.get(self.url), 'La caja está cerrada')
        self.assertRedirects(self.vender([f'{self.lomo.pk}:1']), reverse('caja'))
        self.assertFalse(Pago.objects.exists())

    def test_mesero_no_vende(self):
        self.usuario('Mesero')
        self.assertEqual(self.client.get(self.url).status_code, 403)


class PlanEmprendedorTests(Base):
    """Plan sin mesas: solo venta rápida, caja y administración; lo demás muestra 'no incluido'."""

    def setUp(self):
        super().setUp()
        self.sucursal.plan = Plan.objects.get(nombre='Emprendedor')
        self.sucursal.save()

    def test_pantallas_de_mesas_cocina_y_delivery_bloqueadas(self):
        self.admin()
        for url in ['mesas', 'entregas', 'reservas', 'cocina', 'mesas_gestion', 'nuevo_pedido', 'reserva_nueva']:
            r = self.client.get(reverse(url))
            self.assertEqual(r.status_code, 403, url)
            self.assertContains(r, 'no está habilitada', status_code=403)
            self.assertNotContains(r, 'Avanzado', status_code=403)  # el cliente no ve los planes
        self.assertEqual(self.client.post(reverse('abrir_pedido', args=[self.mesa.pk])).status_code, 403)
        self.assertFalse(Pedido.objects.exists())

    def test_menu_sin_mesas_y_con_venta_rapida(self):
        self.admin()
        r = self.client.get(reverse('dashboard'))
        self.assertContains(r, reverse('venta'))
        self.assertNotContains(r, f'href="{reverse("mesas")}"')
        self.assertNotContains(r, f'href="{reverse("cocina")}"')

    def test_cajera_entra_directo_a_venta_rapida(self):
        self.usuario('Caja')
        self.assertRedirects(self.client.get(reverse('inicio')), reverse('venta'))

    def test_reportes_basicos_sin_exportar(self):
        self.admin()
        r = self.client.get(reverse('reportes'), {'periodo': 'hoy', 'exportar': 'ventas'})
        self.assertEqual(r['Content-Type'].split(';')[0], 'text/html')
        self.assertFalse(r.context['avanzado'])
        self.assertContains(r, 'Hay más reportes disponibles')
        self.assertNotContains(r, 'Estándar')
        self.assertNotContains(r, '>Horas pico</h2>')

    def test_al_bajar_de_plan_se_puede_cobrar_lo_que_quedo_abierto(self):
        pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=pedido, plato=self.lomo)
        self.usuario('Caja')
        self.assertEqual(self.client.get(reverse('cobrar', args=[pedido.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('pedido', args=[pedido.pk])).status_code, 200)

    def test_al_subir_de_plan_se_activa_al_momento(self):
        self.admin()
        self.assertEqual(self.client.get(reverse('mesas')).status_code, 403)
        self.sucursal.plan = Plan.objects.get(nombre='Estándar')
        self.sucursal.save()
        self.assertEqual(self.client.get(reverse('mesas')).status_code, 200)
        r = self.client.get(reverse('reportes'), {'periodo': 'hoy', 'exportar': 'ventas'})
        self.assertEqual(r['Content-Type'].split(';')[0], 'text/csv')
