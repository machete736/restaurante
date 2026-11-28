from django.urls import reverse
from django.utils import timezone

from ..models import Pedido, PedidoItem
from .base import Base

Item = PedidoItem.Estado


class CocinaTests(Base):
    def test_listo_no_toca_platos_que_cocina_no_vio(self):
        pedido = Pedido.objects.create(mesa=self.mesa)
        visto = PedidoItem.objects.create(pedido=pedido, plato=self.lomo, estado=Item.EN_COCINA)
        nuevo = PedidoItem.objects.create(pedido=pedido, plato=self.chicha, estado=Item.EN_COCINA)
        self.usuario('Cocina')
        self.client.post(reverse('marcar_listo', args=[pedido.pk]), {'items': [visto.pk]})
        visto.refresh_from_db()
        nuevo.refresh_from_db()
        self.assertEqual((visto.estado, nuevo.estado), (Item.LISTO, Item.EN_COCINA))

    def test_estado_avisa_cuando_llega_un_pedido_nuevo(self):
        """La pantalla de cocina compara la 'marca' para saber si debe sonar la campana."""
        self.usuario('Cocina')
        antes = self.client.get(reverse('cocina_estado')).json()
        self.assertEqual(antes, {'marca': 0, 'pendientes': 0})
        pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=pedido, plato=self.lomo, estado=Item.EN_COCINA, enviado_en=timezone.now())
        despues = self.client.get(reverse('cocina_estado')).json()
        self.assertGreater(despues['marca'], antes['marca'])
        self.assertEqual(despues['pendientes'], 1)

    def test_listo_por_fetch_no_recarga(self):
        pedido = Pedido.objects.create(mesa=self.mesa)
        item = PedidoItem.objects.create(pedido=pedido, plato=self.lomo, estado=Item.EN_COCINA)
        self.usuario('Cocina')
        r = self.client.post(reverse('marcar_listo', args=[pedido.pk]), {'items': [item.pk]}, HTTP_X_REQUESTED_WITH='fetch')
        self.assertEqual(r.status_code, 204)

    def test_comandas_parciales_y_colores(self):
        pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=pedido, plato=self.lomo, estado=Item.EN_COCINA,
                                  enviado_en=timezone.now() - timezone.timedelta(minutes=20))
        self.usuario('Cocina')
        r = self.client.get(reverse('cocina') + '?parcial=1')
        self.assertContains(r, 'id="comandas"')
        self.assertContains(r, 'demorada')
        self.assertNotContains(r, '<html')
