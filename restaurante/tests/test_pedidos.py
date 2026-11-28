from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse

from ..models import Pedido, PedidoItem
from .base import Base

Item = PedidoItem.Estado


class PedidoModeloTests(Base):
    def test_total_suma_cantidad_por_precio(self):
        pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=pedido, plato=self.lomo, cantidad=2)
        PedidoItem.objects.create(pedido=pedido, plato=self.chicha, cantidad=3)
        self.assertEqual(pedido.total, Decimal('89.00'))

    def test_cambiar_precio_no_altera_pedido_existente(self):
        pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=pedido, plato=self.lomo)
        self.lomo.precio = Decimal('40.00')
        self.lomo.save()
        self.assertEqual(pedido.total, Decimal('32.50'))

    def test_un_solo_pedido_abierto_por_mesa(self):
        Pedido.objects.create(mesa=self.mesa)
        with self.assertRaises(IntegrityError):
            Pedido.objects.create(mesa=self.mesa)

    def test_validacion_muestra_mensaje_de_mesa_ocupada(self):
        Pedido.objects.create(mesa=self.mesa)
        with self.assertRaisesMessage(ValidationError, 'Esta mesa ya tiene un pedido activo.'):
            Pedido(mesa=self.mesa).full_clean()

    def test_cantidad_cero_rechazada(self):
        pedido = Pedido.objects.create(mesa=self.mesa)
        with self.assertRaises(IntegrityError):
            PedidoItem.objects.create(pedido=pedido, plato=self.lomo, cantidad=0)

    def test_bd_rechaza_delivery_sin_direccion_y_mesa_sin_mesa(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Pedido.objects.create(tipo=Pedido.Tipo.DELIVERY, cliente='Ana')
        with self.assertRaises(IntegrityError):
            Pedido.objects.create(tipo=Pedido.Tipo.MESA)


class MeseroTests(Base):
    def test_flujo_completo_mesero_cocina_caja(self):
        self.usuario('Mesero')
        r = self.client.post(reverse('abrir_pedido', args=[self.mesa.pk]))
        pedido = Pedido.objects.get(mesa=self.mesa, estado=Pedido.Estado.ABIERTO)
        self.assertRedirects(r, reverse('pedido', args=[pedido.pk]))
        self.client.post(reverse('agregar_item', args=[pedido.pk]), {'plato': self.lomo.pk, 'cantidad': 2, 'nota': 'sin huevo'})
        self.client.post(reverse('enviar_a_cocina', args=[pedido.pk]))
        item = pedido.items.get()
        self.assertEqual((item.estado, item.cantidad, item.nota), (Item.EN_COCINA, 2, 'sin huevo'))

        self.usuario('Cocina')
        self.client.post(reverse('marcar_listo', args=[pedido.pk]), {'items': [item.pk]})
        item.refresh_from_db()
        self.assertEqual(item.estado, Item.LISTO)

        self.usuario('Caja')
        r = self.client.post(reverse('cobrar', args=[pedido.pk]), {'metodo_pago': 'qr', 'items': [item.pk], 'liberar': 'on'})
        pago = pedido.pagos.get()
        self.assertRedirects(r, reverse('recibo', args=[pago.pk]) + '?imprimir=1')
        pedido.refresh_from_db()
        self.assertEqual((pedido.estado, pago.metodo, pago.monto), (Pedido.Estado.PAGADO, 'qr', Decimal('65.00')))
        self.assertContains(self.client.get(reverse('recibo', args=[pago.pk])), '65,00')

    def test_abrir_mesa_ocupada_reutiliza_pedido(self):
        self.usuario('Mesero')
        url = reverse('abrir_pedido', args=[self.mesa.pk])
        self.client.post(url)
        self.client.post(url)
        self.assertEqual(Pedido.objects.filter(mesa=self.mesa).count(), 1)

    def test_no_agrega_plato_no_disponible(self):
        self.usuario('Mesero')
        self.lomo.disponible = False
        self.lomo.save()
        pedido = Pedido.objects.create(mesa=self.mesa)
        self.client.post(reverse('agregar_item', args=[pedido.pk]), {'plato': self.lomo.pk, 'cantidad': 1})
        self.assertFalse(pedido.items.exists())

    def test_no_agrega_a_pedido_cerrado(self):
        self.usuario('Mesero')
        pedido = Pedido.objects.create(mesa=self.mesa, estado=Pedido.Estado.PAGADO)
        r = self.client.post(reverse('agregar_item', args=[pedido.pk]), {'plato': self.lomo.pk, 'cantidad': 1})
        self.assertEqual(r.status_code, 404)

    def test_no_quita_plato_ya_enviado(self):
        self.usuario('Mesero')
        pedido = Pedido.objects.create(mesa=self.mesa)
        item = PedidoItem.objects.create(pedido=pedido, plato=self.lomo, estado=Item.EN_COCINA)
        self.assertEqual(self.client.post(reverse('cambiar_cantidad', args=[item.pk]), {'delta': '-1'}).status_code, 404)


class LlevarDeliveryTests(Base):
    def test_crea_pedido_para_llevar_sin_mesa(self):
        self.usuario('Mesero')
        self.client.post(reverse('nuevo_pedido'), {'tipo': 'llevar', 'cliente': 'Juan'})
        pedido = Pedido.objects.get()
        self.assertEqual((pedido.mesa, pedido.destino), (None, 'Para llevar · Juan'))

    def test_cliente_vacio_queda_sin_nombre(self):
        self.usuario('Mesero')
        self.client.post(reverse('nuevo_pedido'), {'tipo': 'llevar', 'cliente': ''})
        self.assertEqual(Pedido.objects.get().cliente, 'Sin nombre')

    def test_delivery_exige_telefono_y_direccion(self):
        self.usuario('Mesero')
        r = self.client.post(reverse('nuevo_pedido'), {'tipo': 'delivery', 'cliente': 'Ana'})
        self.assertEqual(set(r.context['form'].errors), {'telefono', 'direccion'})

    def test_rechaza_numeros_en_nombre_y_letras_en_telefono(self):
        self.usuario('Mesero')
        r = self.client.post(reverse('nuevo_pedido'), {'tipo': 'delivery', 'cliente': 'Ana2', 'telefono': '7abc123', 'direccion': 'Calle 1'})
        self.assertEqual(set(r.context['form'].errors), {'cliente', 'telefono'})

    def test_acepta_telefono_boliviano_y_nombre_con_tildes(self):
        self.usuario('Mesero')
        self.client.post(reverse('nuevo_pedido'), {
            'tipo': 'delivery', 'cliente': 'José Ñuflo', 'telefono': '+59171234567', 'direccion': 'Av. 6 de Agosto 123',
        })
        self.assertEqual(Pedido.objects.get().telefono, '+59171234567')

    def test_delivery_muestra_mapa(self):
        self.usuario('Mesero')
        p = Pedido.objects.create(tipo=Pedido.Tipo.DELIVERY, cliente='Ana', telefono='7000000', direccion='Calle 1')
        self.assertContains(self.client.get(reverse('pedido', args=[p.pk])), 'maps.google.com/maps?q=Calle%201')


class AgruparPlatosTests(Base):
    def setUp(self):
        super().setUp()
        self.usuario('Mesero')
        self.pedido = Pedido.objects.create(mesa=self.mesa)
        self.url = reverse('agregar_item', args=[self.pedido.pk])

    def test_mismo_plato_suma_en_la_misma_fila(self):
        for _ in range(3):
            self.client.post(self.url, {'plato': self.chicha.pk, 'cantidad': 1})
        item = self.pedido.items.get()
        self.assertEqual(item.cantidad, 3)

    def test_nota_distinta_o_para_llevar_van_en_otra_fila(self):
        self.client.post(self.url, {'plato': self.lomo.pk, 'cantidad': 1})
        self.client.post(self.url, {'plato': self.lomo.pk, 'cantidad': 1, 'nota': 'sin huevo'})
        self.client.post(self.url, {'plato': self.lomo.pk, 'cantidad': 2, 'para_llevar': 'on'})
        self.client.post(self.url, {'plato': self.lomo.pk, 'cantidad': 1, 'para_llevar': 'on'})
        filas = list(self.pedido.items.order_by('pk').values_list('nota', 'para_llevar', 'cantidad'))
        self.assertEqual(filas, [('', False, 1), ('sin huevo', False, 1), ('', True, 3)])

    def test_no_suma_a_lo_ya_enviado_a_cocina(self):
        PedidoItem.objects.create(pedido=self.pedido, plato=self.chicha, estado=Item.EN_COCINA)
        self.client.post(self.url, {'plato': self.chicha.pk, 'cantidad': 1})
        self.assertEqual(self.pedido.items.count(), 2)

    def test_botones_menos_y_mas(self):
        item = PedidoItem.objects.create(pedido=self.pedido, plato=self.chicha, cantidad=2)
        url = reverse('cambiar_cantidad', args=[item.pk])
        self.client.post(url, {'delta': '1'})
        item.refresh_from_db()
        self.assertEqual(item.cantidad, 3)
        for _ in range(3):
            self.client.post(url, {'delta': '-1'})
        self.assertFalse(PedidoItem.objects.filter(pk=item.pk).exists())

    def test_para_llevar_se_cobra_junto_y_sale_en_su_apartado(self):
        PedidoItem.objects.create(pedido=self.pedido, plato=self.lomo, cantidad=4)
        PedidoItem.objects.create(pedido=self.pedido, plato=self.lomo, cantidad=2, para_llevar=True)
        r = self.client.get(reverse('pedido', args=[self.pedido.pk]))
        self.assertContains(r, 'apartado-llevar')
        self.assertContains(r, 'No pagado', count=2)
        self.usuario('Caja')
        self.client.post(reverse('cobrar', args=[self.pedido.pk]), {
            'metodo_pago': 'qr', 'items': list(self.pedido.items.values_list('pk', flat=True)), 'liberar': 'on',
        })
        pago = self.pedido.pagos.get()
        self.assertEqual(pago.monto, Decimal('195.00'))  # 6 x 32.50, un solo cobro
        recibo = self.client.get(reverse('recibo', args=[pago.pk]))
        self.assertContains(recibo, 'PARA LLEVAR')
        # Pagado -> a cocina automáticamente, con su marca de para llevar.
        self.assertFalse(self.pedido.items.filter(estado=Item.PENDIENTE).exists())
        self.usuario('Cocina')
        self.assertContains(self.client.get(reverse('cocina')), 'PARA LLEVAR')
