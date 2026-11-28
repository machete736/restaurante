from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from ..models import Configuracion, Mesa, Pago, Pedido, PedidoItem, Reserva, coordenadas
from ..templatetags.restaurante import whatsapp
from .base import Base

Item = PedidoItem.Estado


class UbicacionTests(Base):
    def test_coordenadas_de_enlaces_y_texto(self):
        casos = {
            'https://www.google.com/maps/place/@-16.500123,-68.150456,17z': (Decimal('-16.500123'), Decimal('-68.150456')),
            'https://maps.google.com/?q=-17.7833,-63.1821': (Decimal('-17.783300'), Decimal('-63.182100')),
            '-16.5000, -68.1500': (Decimal('-16.500000'), Decimal('-68.150000')),
            'https://maps.app.goo.gl/AbCdEf': None,
            'Calle 5 #123': None,
        }
        for texto, esperado in casos.items():
            self.assertEqual(coordenadas(texto), esperado, texto)

    def test_delivery_con_ubicacion_sin_direccion(self):
        self.usuario('Mesero')
        self.client.post(reverse('nuevo_pedido'), {
            'tipo': 'delivery', 'cliente': 'Ana', 'telefono': '71234567',
            'ubicacion': 'Mi ubicación: https://maps.google.com/?q=-16.5,-68.15 ', 'hora_entrega': '13:30',
        })
        p = Pedido.objects.get()
        # Sin decimales suficientes no se toma como coordenada: queda como enlace para abrir.
        self.assertIsNone(p.lat)
        self.assertEqual(p.direccion, 'Ver ubicación enviada')
        self.assertEqual(p.hora_entrega.strftime('%H:%M'), '13:30')
        pagina = self.client.get(reverse('pedido', args=[p.pk]))
        self.assertContains(pagina, 'https://wa.me/59171234567')

    def test_mapa_con_coordenadas_exactas(self):
        self.usuario('Mesero')
        p = Pedido.objects.create(tipo=Pedido.Tipo.DELIVERY, cliente='Ana', telefono='7000000', direccion='x', ubicacion='-16.500123, -68.150456')
        r = self.client.get(reverse('pedido', args=[p.pk]))
        self.assertContains(r, 'destination=-16.500123,-68.150456')

    def test_whatsapp_con_codigo_de_pais(self):
        self.assertEqual(whatsapp('71234567', '591'), 'https://wa.me/59171234567')
        self.assertEqual(whatsapp('+51 987 654 321', '591'), 'https://wa.me/51987654321')
        self.assertEqual(whatsapp('', '591'), '')


class TableroEntregasTests(Base):
    def test_etapas_y_entrega(self):
        self.usuario('Mesero')
        d = Pedido.objects.create(tipo=Pedido.Tipo.DELIVERY, cliente='Ana', telefono='7000000', direccion='Calle 1')
        self.assertEqual(d.etapa, 'nuevo')
        item = PedidoItem.objects.create(pedido=d, plato=self.lomo, estado=Item.EN_COCINA)
        self.assertEqual(Pedido.objects.get(pk=d.pk).etapa, 'preparando')
        PedidoItem.objects.filter(pk=item.pk).update(estado=Item.LISTO)
        self.assertEqual(Pedido.objects.get(pk=d.pk).etapa, 'listo')
        r = self.client.get(reverse('entregas'))
        self.assertEqual(r.status_code, 200)
        self.assertIn(d, r.context['columnas'][2][3])  # columna "Listos"

        self.client.post(reverse('entrega_salir', args=[d.pk]), {'repartidor': 'Pedro'})
        d.refresh_from_db()
        self.assertEqual((d.etapa, d.repartidor), ('en_camino', 'Pedro'))
        self.client.post(reverse('entrega_entregar', args=[d.pk]))
        d.refresh_from_db()
        self.assertEqual(d.etapa, 'entregado')
        self.assertEqual(d.items.get().estado, Item.ENTREGADO)

    def test_entregados_de_otros_dias_no_aparecen(self):
        self.usuario('Mesero')
        viejo = Pedido.objects.create(tipo=Pedido.Tipo.LLEVAR, cliente='Juan')
        Pedido.objects.filter(pk=viejo.pk).update(entregado_en=timezone.now() - timedelta(days=2))
        r = self.client.get(reverse('entregas'))
        self.assertFalse(any(viejo in col[3] for col in r.context['columnas']))


class MoverMesaTests(Base):
    def test_mueve_platos_y_pagos_a_una_mesa_libre(self):
        cajero = self.usuario('Caja')
        pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=pedido, plato=self.lomo)
        Pago.objects.create(pedido=pedido, metodo='qr', monto=Decimal('32.50'), turno=cajero.turnos.get())
        nueva = Mesa.objects.create(numero=7)
        self.client.post(reverse('mover_mesa', args=[pedido.pk]), {'mesa': nueva.pk})
        pedido.refresh_from_db()
        self.assertEqual((pedido.mesa, pedido.items.count(), pedido.pagos.count()), (nueva, 1, 1))
        # La mesa anterior queda libre: se puede abrir otro pedido en ella.
        self.client.post(reverse('abrir_pedido', args=[self.mesa.pk]))
        self.assertTrue(Pedido.objects.filter(mesa=self.mesa, estado=Pedido.Estado.ABIERTO).exists())

    def test_no_mueve_a_una_mesa_ocupada(self):
        self.usuario('Mesero')
        pedido = Pedido.objects.create(mesa=self.mesa)
        ocupada = Mesa.objects.create(numero=2)
        Pedido.objects.create(mesa=ocupada)
        self.client.post(reverse('mover_mesa', args=[pedido.pk]), {'mesa': ocupada.pk})
        pedido.refresh_from_db()
        self.assertEqual(pedido.mesa, self.mesa)


class ReservasTests(Base):
    def datos(self, **extra):
        return {'cliente': 'Familia Rojas', 'telefono': '71234567', 'fecha': str(timezone.localdate()), 'hora': '20:00',
                'personas': '4', 'mesa': self.mesa.pk, 'notas': 'Cumpleaños', 'estado': 'pendiente', **extra}

    def test_crear_y_ver_en_la_agenda(self):
        self.usuario('Mesero')
        r = self.client.post(reverse('reserva_nueva'), self.datos())
        self.assertEqual(r.status_code, 302)
        agenda = self.client.get(reverse('reservas'))
        self.assertContains(agenda, 'Familia Rojas')
        self.assertEqual(agenda.context['personas'], 4)

    def test_no_reserva_misma_mesa_a_la_misma_hora_ni_mas_personas_que_sillas(self):
        self.usuario('Mesero')
        self.client.post(reverse('reserva_nueva'), self.datos())
        r = self.client.post(reverse('reserva_nueva'), self.datos(cliente='Otro', hora='20:30'))
        self.assertIn('mesa', r.context['form'].errors)
        r = self.client.post(reverse('reserva_nueva'), self.datos(cliente='Grupo', hora='13:00', personas='9'))
        self.assertIn('mesa', r.context['form'].errors)
        self.assertEqual(Reserva.objects.count(), 1)

    def test_llego_abre_la_mesa(self):
        self.usuario('Mesero')
        reserva = Reserva.objects.create(cliente='Ana', fecha=timezone.localdate(), hora='20:00', personas=2, mesa=self.mesa)
        r = self.client.post(reverse('reserva_estado', args=[reserva.pk]), {'estado': 'llego'})
        pedido = Pedido.objects.get(mesa=self.mesa, estado=Pedido.Estado.ABIERTO)
        self.assertRedirects(r, reverse('pedido', args=[pedido.pk]))
        reserva.refresh_from_db()
        self.assertEqual(reserva.estado, 'llego')

    def test_salon_muestra_reserva_proxima(self):
        self.usuario('Mesero')
        en_una_hora = (timezone.localtime() + timedelta(hours=1)).time().replace(second=0, microsecond=0)
        if en_una_hora < timezone.localtime().time():  # cerca de medianoche: no aplica
            return
        Reserva.objects.create(cliente='Ana', fecha=timezone.localdate(), hora=en_una_hora, personas=2, mesa=self.mesa)
        self.assertContains(self.client.get(reverse('mesas')), 'Reservada')


class ModoCocinaTests(Base):
    def test_ticket_imprime_comanda_al_enviar(self):
        conf = Configuracion.actual()
        conf.modo_cocina = Configuracion.ModoCocina.TICKET
        conf.save()
        self.usuario('Mesero')
        pedido = Pedido.objects.create(mesa=self.mesa)
        item = PedidoItem.objects.create(pedido=pedido, plato=self.lomo, cantidad=2)
        r = self.client.post(reverse('enviar_a_cocina', args=[pedido.pk]))
        self.assertRedirects(r, f"{reverse('comanda', args=[pedido.pk])}?items={item.pk}&imprimir=1")
        comanda = self.client.get(r.url)
        self.assertContains(comanda, '2 x Silpancho')
        # Sin pantalla de cocina, el menú no la muestra.
        self.assertNotContains(comanda, 'title="Cocina"')

    def test_sistema_vuelve_a_mesas(self):
        self.usuario('Mesero')
        pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=pedido, plato=self.lomo)
        self.assertRedirects(self.client.post(reverse('enviar_a_cocina', args=[pedido.pk])), reverse('mesas'))


class DashboardNuevoTests(Base):
    def test_carga_con_alertas_y_salon(self):
        self.admin()
        pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=pedido, plato=self.lomo, estado=Item.EN_COCINA,
                                  enviado_en=timezone.now() - timedelta(minutes=40))
        r = self.client.get(reverse('dashboard'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.context['demoradas']), 1)
        self.assertEqual(r.context['mesas'][0].estado_dash, 'ocupada')
