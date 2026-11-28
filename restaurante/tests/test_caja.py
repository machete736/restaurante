from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.urls import reverse

from ..models import Configuracion, Egreso, Mesa, Pago, Pedido, PedidoItem, Turno
from .base import Base

Item = PedidoItem.Estado


def ids(pedido):
    return [i.pk for i in pedido.items.filter(pago__isnull=True)]


class CobroTests(Base):
    def setUp(self):
        super().setUp()
        self.pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=self.pedido, plato=self.lomo, cantidad=2)  # 65.00
        self.cajero = self.usuario('Caja')

    def cobrar(self, pedido=None, **datos):
        pedido = pedido or self.pedido
        datos.setdefault('items', ids(pedido))
        datos.setdefault('liberar', 'on')
        return self.client.post(reverse('cobrar', args=[pedido.pk]), datos)

    def test_calcula_cambio_en_efectivo_y_recibo(self):
        self.cobrar(metodo_pago='efectivo', monto_recibido='100')
        pago = Pago.objects.get()
        self.assertEqual((pago.recibido, pago.vuelto), (Decimal('100'), Decimal('35.00')))
        r = self.client.get(reverse('recibo', args=[pago.pk]))
        self.assertContains(r, '35,00')
        self.assertNotContains(r, 'class="card ticket comanda-cocina')  # modo "en el sistema": solo copia del cliente
        conf = Configuracion.actual()
        conf.modo_cocina = Configuracion.ModoCocina.TICKET
        conf.save()
        self.assertContains(self.client.get(reverse('recibo', args=[pago.pk])), 'class="card ticket comanda-cocina')

    def test_rechaza_recibido_menor_al_total(self):
        r = self.cobrar(metodo_pago='efectivo', monto_recibido='50')
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Pago.objects.exists())

    def test_monto_se_ignora_si_no_es_efectivo(self):
        self.cobrar(metodo_pago='qr', monto_recibido='10')
        self.assertIsNone(Pago.objects.get().recibido)

    def test_no_se_anula_pedido_con_cobros(self):
        self.cobrar(metodo_pago='qr', liberar='')
        self.client.post(reverse('anular', args=[self.pedido.pk]))
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, Pedido.Estado.ABIERTO)

    def test_no_cobra_dos_veces_los_mismos_platos(self):
        items = ids(self.pedido)
        self.cobrar(metodo_pago='efectivo', items=items, liberar='')
        self.cobrar(metodo_pago='qr', items=items, liberar='')
        self.assertEqual(Pago.objects.count(), 1)

    def test_pagar_antes_y_despues_de_consumir(self):
        """Pagan al pedir (sin liberar la mesa), luego piden algo más y lo pagan al irse."""
        self.cobrar(metodo_pago='qr', liberar='')
        self.pedido.refresh_from_db()
        self.assertEqual((self.pedido.estado, self.pedido.saldo), (Pedido.Estado.ABIERTO, 0))
        # Lo pagado y no enviado pasó a cocina.
        self.assertEqual(self.pedido.items.get().estado, Item.EN_COCINA)

        PedidoItem.objects.create(pedido=self.pedido, plato=self.chicha, cantidad=2)  # 16.00 más
        self.assertEqual(self.pedido.saldo, Decimal('16.00'))
        self.cobrar(metodo_pago='efectivo', liberar='on')
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, Pedido.Estado.PAGADO)
        self.assertEqual([p.monto for p in self.pedido.pagos.order_by('pk')], [Decimal('65.00'), Decimal('16.00')])

    def test_platos_agregados_mientras_se_cobra_quedan_para_otro_cobro(self):
        vistos = ids(self.pedido)
        tarde = PedidoItem.objects.create(pedido=self.pedido, plato=self.chicha)
        self.cobrar(metodo_pago='qr', items=vistos)
        self.pedido.refresh_from_db()
        tarde.refresh_from_db()
        self.assertIsNone(tarde.pago)
        self.assertEqual(self.pedido.estado, Pedido.Estado.ABIERTO)  # no se libera con saldo pendiente

    def test_liberar_mesa_solo_sin_saldo(self):
        self.client.post(reverse('liberar', args=[self.pedido.pk]))
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, Pedido.Estado.ABIERTO)
        self.cobrar(metodo_pago='qr', liberar='')
        self.client.post(reverse('liberar', args=[self.pedido.pk]))
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, Pedido.Estado.PAGADO)

    def test_cobro_adelantado_para_llevar_sigue_en_cocina(self):
        llevar = Pedido.objects.create(tipo=Pedido.Tipo.LLEVAR, cliente='Juan')
        PedidoItem.objects.create(pedido=llevar, plato=self.lomo)
        self.cobrar(llevar, metodo_pago='qr')
        llevar.refresh_from_db()
        self.assertEqual(llevar.estado, Pedido.Estado.PAGADO)  # sin mesa: se cierra al pagar todo
        self.usuario('Cocina')
        self.assertContains(self.client.get(reverse('cocina')), 'Para llevar · Juan')

    def test_delivery_suma_envio(self):
        d = Pedido.objects.create(tipo=Pedido.Tipo.DELIVERY, cliente='Ana', telefono='7000000', direccion='Calle 1')
        PedidoItem.objects.create(pedido=d, plato=self.lomo)  # 32.50
        self.cobrar(d, metodo_pago='efectivo', costo_envio='7.50', monto_recibido='50')
        pago = d.pagos.get()
        d.refresh_from_db()
        self.assertEqual((pago.monto, pago.costo_envio, pago.vuelto, d.saldo), (Decimal('40.00'), Decimal('7.50'), Decimal('10.00'), 0))
        self.assertContains(self.client.get(reverse('recibo', args=[pago.pk])), 'Envío')

    def test_envio_se_ignora_fuera_de_delivery(self):
        self.cobrar(metodo_pago='qr', costo_envio='10')
        self.assertEqual(Pago.objects.get().monto, Decimal('65.00'))


class TurnoTests(Base):
    def setUp(self):
        super().setUp()
        self.pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=self.pedido, plato=self.lomo, cantidad=2)  # 65.00
        self.cajero = self.usuario('Caja', turno=False)

    def test_sin_caja_abierta_no_se_puede_cobrar(self):
        r = self.client.post(reverse('cobrar', args=[self.pedido.pk]), {'metodo_pago': 'qr', 'items': ids(self.pedido)})
        self.assertRedirects(r, reverse('caja'))
        self.assertFalse(Pago.objects.exists())

    def test_corte_de_caja_con_egresos(self):
        self.client.post(reverse('abrir_turno'), {'monto_inicial': '100'})
        turno = Turno.objects.get(cajero=self.cajero)
        self.client.post(reverse('cobrar', args=[self.pedido.pk]), {'metodo_pago': 'efectivo', 'items': ids(self.pedido), 'liberar': 'on'})
        otro = Pedido.objects.create(mesa=Mesa.objects.create(numero=2))
        PedidoItem.objects.create(pedido=otro, plato=self.chicha)  # 8.00
        self.client.post(reverse('cobrar', args=[otro.pk]), {'metodo_pago': 'qr', 'items': ids(otro), 'liberar': 'on'})
        mesero = self.miembro(User.objects.create_user('pepe', first_name='Pepe'))
        self.client.post(reverse('egresos'), {'categoria': 'sueldo', 'monto': '30', 'empleado': mesero.pk, 'descripcion': 'Adelanto', 'metodo': 'caja'})
        self.client.post(reverse('egresos'), {'categoria': 'insumos', 'monto': '50', 'descripcion': 'Transferencia', 'metodo': 'transferencia'})

        r = turno.resumen()
        # 100 inicial + 65 efectivo - 30 sueldo (la compra por transferencia no sale de la caja)
        self.assertEqual((r['n_pagos'], r['total'], r['egresos_caja'], r['efectivo_esperado']),
                         (2, Decimal('73.00'), Decimal('30.00'), Decimal('135.00')))

        resp = self.client.post(reverse('cerrar_turno'), {'monto_contado': '130', 'notas': ''})
        self.assertRedirects(resp, reverse('corte', args=[turno.pk]) + '?imprimir=1')
        turno.refresh_from_db()
        self.assertEqual(turno.resumen()['diferencia'], Decimal('-5.00'))  # faltan 5
        self.assertContains(self.client.get(reverse('corte', args=[turno.pk])), 'Sueldo / pago a empleado')

        # El siguiente turno empieza de cero.
        self.client.post(reverse('abrir_turno'), {'monto_inicial': '0'})
        self.assertEqual(Turno.objects.get(cajero=self.cajero, cerrado_en__isnull=True).resumen()['total'], 0)

    def test_un_cajero_no_ve_el_corte_de_otro(self):
        turno = Turno.objects.create(cajero=User.objects.create_user('otro'))
        self.assertEqual(self.client.get(reverse('corte', args=[turno.pk])).status_code, 403)

    def test_abrir_caja_no_redirige_fuera_del_sitio(self):
        r = self.client.post(reverse('abrir_turno'), {'monto_inicial': '0', 'siguiente': 'https://malo.example/'})
        self.assertRedirects(r, reverse('caja'))


class EgresoTests(Base):
    def test_sueldo_exige_empleado(self):
        self.usuario('Caja')
        r = self.client.post(reverse('egresos'), {'categoria': 'sueldo', 'monto': '30', 'descripcion': 'x', 'metodo': 'caja'})
        self.assertIn('empleado', r.context['form'].errors)
        self.assertFalse(Egreso.objects.exists())

    def test_de_caja_exige_caja_abierta(self):
        self.usuario('Caja', turno=False)
        self.client.post(reverse('egresos'), {'categoria': 'insumos', 'monto': '20', 'descripcion': 'Pan', 'metodo': 'caja'})
        self.assertFalse(Egreso.objects.exists())
        self.client.post(reverse('egresos'), {'categoria': 'insumos', 'monto': '20', 'descripcion': 'Pan', 'metodo': 'transferencia'})
        self.assertIsNone(Egreso.objects.get().turno)

    def test_mesero_no_registra_egresos(self):
        self.usuario('Mesero')
        self.assertEqual(self.client.get(reverse('egresos')).status_code, 403)


class InicioDeSesionTests(Base):
    def entrar(self, usuario):
        self.client.post(reverse('login'), {'username': usuario.username, 'password': 'x'})
        return self.client.get(reverse('inicio'), follow=True)

    def test_cajero_ve_abrir_caja_al_entrar(self):
        u = self.miembro(User.objects.create_user('ana', password='x'))
        u.groups.add(Group.objects.get(name='Caja'))
        self.assertContains(self.entrar(u), 'id="modal-abrir-caja"')
        # Solo la primera pantalla tras entrar.
        self.assertNotContains(self.client.get(reverse('caja')), 'id="modal-abrir-caja"')

    def test_cajero_con_caja_abierta_no_lo_ve(self):
        u = self.miembro(User.objects.create_user('ana', password='x'))
        u.groups.add(Group.objects.get(name='Caja'))
        Turno.objects.create(cajero=u)
        self.assertNotContains(self.entrar(u), 'id="modal-abrir-caja"')

    def test_mesero_no_lo_ve(self):
        u = self.miembro(User.objects.create_user('pepe', password='x'))
        u.groups.add(Group.objects.get(name='Mesero'))
        self.assertNotContains(self.entrar(u), 'id="modal-abrir-caja"')


class CajaUnicaTests(Base):
    def setUp(self):
        super().setUp()
        self.ana = self.usuario('Caja', turno=False)
        self.client.post(reverse('abrir_turno'), {'monto_inicial': '50'})
        self.turno = Turno.objects.get()
        otro = self.miembro(User.objects.create_user('beto', password='x', first_name='Beto'))
        otro.groups.add(Group.objects.get(name='Caja'))
        self.beto = otro

    def test_otro_usuario_no_puede_abrir_otra_caja(self):
        self.client.force_login(self.beto)
        r = self.client.post(reverse('abrir_turno'), {'monto_inicial': '0'}, follow=True)
        self.assertEqual(Turno.objects.filter(cerrado_en__isnull=True).count(), 1)
        self.assertContains(r, 'Solo puede haber una caja abierta')

    def test_la_base_de_datos_tambien_lo_impide(self):
        from django.db import IntegrityError
        with self.assertRaises(IntegrityError):
            Turno.objects.create(cajero=self.beto)

    def test_otro_cajero_cobra_en_la_misma_caja_pero_no_la_cierra(self):
        pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=pedido, plato=self.chicha)
        self.client.force_login(self.beto)
        self.client.post(reverse('cobrar', args=[pedido.pk]), {'metodo_pago': 'efectivo', 'items': ids(pedido), 'liberar': 'on'})
        pago = Pago.objects.get()
        self.assertEqual((pago.turno, pago.cobrado_por), (self.turno, self.beto))
        self.assertContains(self.client.get(reverse('recibo', args=[pago.pk])), 'Cajero: Beto')
        r = self.client.get(reverse('cerrar_turno'))
        self.assertRedirects(r, reverse('caja'))
        # Quien la abrió sí puede cerrarla.
        self.client.force_login(self.ana)
        self.assertEqual(self.client.get(reverse('cerrar_turno')).status_code, 200)

    def test_egreso_de_caja_no_supera_el_efectivo_disponible(self):
        r = self.client.post(reverse('egresos'), {'categoria': 'servicios', 'monto': '80', 'metodo': 'caja', 'descripcion': 'Agua'})
        self.assertIn('monto', r.context['form'].errors)
        self.assertFalse(Egreso.objects.exists())
        self.client.post(reverse('egresos'), {'categoria': 'servicios', 'monto': '50', 'metodo': 'caja', 'descripcion': 'Agua'})
        self.assertEqual(self.turno.resumen()['efectivo_esperado'], 0)
        # Pagado por transferencia no sale de la caja: no tiene ese límite.
        self.client.post(reverse('egresos'), {'categoria': 'alquiler', 'monto': '2000', 'metodo': 'transferencia', 'descripcion': 'Alquiler'})
        self.assertEqual(Egreso.objects.count(), 2)

    def test_efectivo_contado_no_puede_ser_negativo(self):
        r = self.client.post(reverse('cerrar_turno'), {'monto_contado': '-5'})
        self.assertIn('monto_contado', r.context['form'].errors)
        self.turno.refresh_from_db()
        self.assertIsNone(self.turno.cerrado_en)
