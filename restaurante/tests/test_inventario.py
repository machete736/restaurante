"""Inventario y recetas: las ventas descuentan insumos; compras, mermas y conteos; stock por sucursal."""
from decimal import Decimal

from django.urls import reverse

from .. import tenant
from ..models import Empresa, Existencia, Insumo, Movimiento, Pago, Pedido, PedidoItem, Plan, Plato, RecetaLinea, Sucursal
from .base import Base

D = Decimal


def stock(insumo):
    ex = Existencia.objects.filter(insumo=insumo).first()
    return ex.cantidad if ex else D('0')


class InventarioBase(Base):
    def setUp(self):
        super().setUp()
        self.carne = Insumo.objects.create(nombre='Carne', unidad='kg', costo=D('60'))
        self.huevo = Insumo.objects.create(nombre='Huevo', unidad='u', costo=D('1.20'))
        RecetaLinea.objects.create(plato=self.lomo, insumo=self.carne, cantidad=D('0.2'))
        RecetaLinea.objects.create(plato=self.lomo, insumo=self.huevo, cantidad=D('1'))

    def comprar(self, insumo, cantidad, costo=None):
        return self.client.post(reverse('inventario'), {'tipo': 'compra', 'insumo': insumo.pk, 'cantidad': cantidad, 'costo_unitario': costo or ''})


class VentasDescuentanTests(InventarioBase):
    def setUp(self):
        super().setUp()
        self.usuario('Caja')
        self.comprar(self.carne, '5')
        self.comprar(self.huevo, '10')

    def test_cobro_en_caja_descuenta_lo_que_sale_a_cocina(self):
        pedido = Pedido.objects.create(mesa=self.mesa)
        item = PedidoItem.objects.create(pedido=pedido, plato=self.lomo, cantidad=2)
        PedidoItem.objects.create(pedido=pedido, plato=self.chicha)  # sin receta: no descuenta nada
        self.client.post(reverse('cobrar', args=[pedido.pk]), {'metodo_pago': 'efectivo', 'items': [item.pk, item.pk + 1]})
        self.assertEqual((stock(self.carne), stock(self.huevo)), (D('4.6'), D('8')))
        venta = Movimiento.objects.get(insumo=self.carne, tipo='venta')
        self.assertEqual((venta.cantidad, venta.saldo, venta.pago, venta.pedido), (D('-0.4'), D('4.6'), pedido.pagos.get(), pedido))

    def test_se_descuenta_al_enviar_a_cocina_y_no_otra_vez_al_cobrar(self):
        pedido = Pedido.objects.create(mesa=self.mesa)
        item = PedidoItem.objects.create(pedido=pedido, plato=self.lomo, cantidad=1)
        self.client.post(reverse('enviar_a_cocina', args=[pedido.pk]))
        self.assertEqual(stock(self.huevo), D('9'))
        self.client.post(reverse('cobrar', args=[pedido.pk]), {'metodo_pago': 'efectivo', 'items': [item.pk]})
        self.assertEqual(stock(self.huevo), D('9'))

    def test_sin_stock_no_sale_a_cocina(self):
        pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=pedido, plato=self.lomo, cantidad=30)  # 6 kg de carne: hay 5
        r = self.client.post(reverse('enviar_a_cocina', args=[pedido.pk]), follow=True)
        self.assertContains(r, 'No hay stock suficiente: Carne')
        self.assertEqual(pedido.items.get().estado, PedidoItem.Estado.PENDIENTE)
        self.assertEqual((stock(self.carne), stock(self.huevo)), (D('5'), D('10')))  # todo o nada

    def test_no_deja_agregar_mas_de_lo_que_alcanza(self):
        pedido = Pedido.objects.create(mesa=self.mesa)
        url = reverse('agregar_item', args=[pedido.pk])
        self.client.post(url, {'plato': self.lomo.pk, 'cantidad': 9})
        r = self.client.post(url, {'plato': self.lomo.pk, 'cantidad': 2}, follow=True)  # 11 huevos: hay 10
        self.assertContains(r, 'No alcanza el stock para Silpancho')
        self.assertEqual(pedido.items.get().cantidad, 9)

    def test_cobro_sin_stock_no_se_registra(self):
        pedido = Pedido.objects.create(mesa=self.mesa)
        item = PedidoItem.objects.create(pedido=pedido, plato=self.lomo, cantidad=11)
        r = self.client.post(reverse('cobrar', args=[pedido.pk]), {'metodo_pago': 'efectivo', 'items': [item.pk]}, follow=True)
        self.assertContains(r, 'No hay stock suficiente')
        self.assertFalse(pedido.pagos.exists())

    def test_venta_rapida_descuenta_y_marca_lo_agotado(self):
        self.client.post(reverse('venta'), {'linea': [f'{self.lomo.pk}:3'], 'metodo_pago': 'efectivo'})
        self.assertEqual(stock(self.huevo), D('7'))
        r = self.client.post(reverse('venta'), {'linea': [f'{self.lomo.pk}:8'], 'metodo_pago': 'efectivo'})
        self.assertContains(r, 'No alcanza el stock')
        self.assertEqual(Pago.objects.count(), 1)
        self.client.post(reverse('inventario'), {'tipo': 'ajuste', 'insumo': self.huevo.pk, 'cantidad': '0'})
        self.assertIn(self.lomo.pk, self.client.get(reverse('venta')).context['sin_stock'])

    def test_la_base_de_datos_no_acepta_stock_negativo(self):
        from django.db import IntegrityError
        with self.assertRaises(IntegrityError):
            Existencia.objects.filter(insumo=self.carne).update(cantidad=D('-1'))

    def test_plan_sin_inventario_no_descuenta_ni_muestra_la_pantalla(self):
        Movimiento.objects.all().delete()
        self.sucursal.plan = Plan.objects.get(nombre='Emprendedor')
        self.sucursal.save()
        self.client.post(reverse('venta'), {'linea': [f'{self.lomo.pk}:1'], 'metodo_pago': 'efectivo'})
        self.assertFalse(Movimiento.objects.exists())
        self.assertEqual(self.client.get(reverse('inventario')).status_code, 403)


class MovimientosTests(InventarioBase):
    def setUp(self):
        super().setUp()
        self.usuario('Caja')

    def test_compra_suma_y_actualiza_el_costo(self):
        self.comprar(self.carne, '10', '65')
        self.carne.refresh_from_db()
        self.assertEqual((stock(self.carne), self.carne.costo), (D('10'), D('65')))

    def test_merma_mayor_al_stock_rechazada(self):
        self.comprar(self.carne, '1')
        r = self.client.post(reverse('inventario'), {'tipo': 'merma', 'insumo': self.carne.pk, 'cantidad': '2'}, follow=True)
        self.assertContains(r, 'La merma no puede ser mayor al stock')
        self.assertEqual(stock(self.carne), D('1'))

    def test_merma_resta_y_conteo_deja_lo_contado(self):
        self.comprar(self.carne, '10')
        self.client.post(reverse('inventario'), {'tipo': 'merma', 'insumo': self.carne.pk, 'cantidad': '0,5', 'nota': 'se quemó'})
        self.assertEqual(stock(self.carne), D('9.5'))
        self.client.post(reverse('inventario'), {'tipo': 'ajuste', 'insumo': self.carne.pk, 'cantidad': '8'})
        self.assertEqual(stock(self.carne), D('8'))
        ajuste = Movimiento.objects.get(tipo='ajuste')
        self.assertEqual(ajuste.cantidad, D('-1.5'))
        self.client.post(reverse('inventario'), {'tipo': 'ajuste', 'insumo': self.carne.pk, 'cantidad': '8'})
        self.assertEqual(Movimiento.objects.filter(tipo='ajuste').count(), 1)  # conteo igual: no crea movimiento

    def test_compra_en_cero_rechazada(self):
        r = self.comprar(self.carne, '0')
        self.assertIn('cantidad', r.context['form'].errors)
        self.assertFalse(Movimiento.objects.exists())

    def test_estados_y_alerta_en_el_dashboard(self):
        Existencia.objects.create(insumo=self.carne, cantidad=D('1'), minimo=D('2'))
        Existencia.objects.create(insumo=self.huevo, cantidad=D('30'), minimo=D('12'))
        r = self.client.get(reverse('inventario'))
        self.assertEqual((r.context['n_bajo'], r.context['n_agotado']), (1, 0))
        self.assertEqual([i.nombre for i in self.client.get(reverse('inventario'), {'ver': 'bajo'}).context['insumos']], ['Carne'])
        self.admin()
        self.assertContains(self.client.get(reverse('dashboard')), 'con stock bajo')

    def test_kardex(self):
        self.comprar(self.carne, '3', '62')
        r = self.client.get(reverse('kardex', args=[self.carne.pk]))
        self.assertContains(r, 'Compra / entrada')
        self.assertContains(r, 'Silpancho')  # dónde se usa

    def test_cajera_registra_movimientos_pero_no_crea_insumos_ni_recetas(self):
        self.assertEqual(self.client.get(reverse('insumo_nuevo')).status_code, 403)
        self.assertEqual(self.client.get(reverse('receta', args=[self.lomo.pk])).status_code, 403)


class RecetasTests(InventarioBase):
    def setUp(self):
        super().setUp()
        self.admin()

    def test_costo_y_margen(self):
        r = self.client.get(reverse('receta', args=[self.lomo.pk]))
        self.assertEqual(r.context['costo'], D('13.20'))  # 0.2 x 60 + 1 x 1.20
        self.assertEqual(r.context['margen_pct'], 59)  # (32.50 - 13.20) / 32.50
        self.assertContains(self.client.get(reverse('platos_gestion')), 'margen 59%')

    def test_agregar_quitar_y_no_repetir(self):
        papa = Insumo.objects.create(nombre='Papa', unidad='kg', costo=D('5'))
        url = reverse('receta', args=[self.lomo.pk])
        self.client.post(url, {'insumo': papa.pk, 'cantidad': '0,25'})
        self.assertTrue(RecetaLinea.objects.filter(plato=self.lomo, insumo=papa, cantidad=D('0.25')).exists())
        r = self.client.post(url, {'insumo': papa.pk, 'cantidad': '1'})
        self.assertIn('insumo', r.context['form'].errors)
        linea = RecetaLinea.objects.get(insumo=papa)
        self.client.post(url, {'quitar': linea.pk})
        self.assertFalse(RecetaLinea.objects.filter(insumo=papa).exists())

    def test_crear_insumo_con_minimo(self):
        self.client.post(reverse('insumo_nuevo'), {'nombre': 'Arroz', 'unidad': 'kg', 'costo': '8', 'activo': 'on', 'minimo': '5'})
        arroz = Insumo.objects.get(nombre='Arroz')
        self.assertEqual(Existencia.objects.get(insumo=arroz).minimo, D('5'))
        r = self.client.post(reverse('insumo_nuevo'), {'nombre': 'arroz', 'unidad': 'kg', 'costo': '8', 'activo': 'on'})
        self.assertIn('nombre', r.context['form'].errors)


class StockPorSucursalTests(InventarioBase):
    def test_cada_sucursal_tiene_su_stock_y_la_misma_receta(self):
        norte = Sucursal.objects.create(empresa=self.empresa, nombre='Norte', plan=Plan.objects.get(nombre='Avanzado'))
        self.usuario('Caja')
        self.comprar(self.carne, '10')
        with tenant.en_sucursal(norte):
            self.assertEqual(stock(self.carne), D('0'))
            self.assertEqual(RecetaLinea.objects.filter(plato=self.lomo).count(), 2)  # la receta es de la empresa

    def test_insumos_de_otra_empresa_no_se_ven(self):
        otra = Sucursal.objects.create(empresa=Empresa.objects.create(nombre='Otra', slug='otra'), nombre='X', plan=Plan.objects.get(nombre='Avanzado'))
        with tenant.en_sucursal(otra):
            ajeno = Insumo.objects.create(nombre='Secreto', unidad='kg')
        self.admin()
        self.assertEqual(self.client.get(reverse('kardex', args=[ajeno.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('insumo_editar', args=[ajeno.pk])).status_code, 404)
        r = self.client.post(reverse('inventario'), {'tipo': 'compra', 'insumo': ajeno.pk, 'cantidad': '5'})
        self.assertIn('insumo', r.context['form'].errors)
        self.assertNotIn(ajeno, list(self.client.get(reverse('receta', args=[self.lomo.pk])).context['form'].fields['insumo'].queryset))


class CompraConteoListaTests(InventarioBase):
    def setUp(self):
        super().setUp()
        self.usuario('Caja')
        from ..models import Turno
        Turno.objects.update(monto_inicial=D('500'))

    def compra(self, filas, **extra):
        datos = {'insumo': [], 'cantidad': [], 'costo': [], **extra}
        for i, c, p in filas:
            datos['insumo'].append(i)
            datos['cantidad'].append(c)
            datos['costo'].append(p)
        return self.client.post(reverse('inventario_compra'), datos)

    def test_compra_de_varios_insumos_y_gasto_en_egresos(self):
        from ..models import Egreso
        from ..models import Proveedor
        mercado = Proveedor.objects.create(nombre='Mercado')
        r = self.compra([(self.carne.pk, '2,5', '62'), (self.huevo.pk, '30', '1,10'), ('', '', '')],
                        proveedor=mercado.pk, comprobante='123', egreso='on', metodo='caja')
        self.assertRedirects(r, reverse('inventario'))
        self.assertEqual((stock(self.carne), stock(self.huevo)), (D('2.5'), D('30')))
        self.carne.refresh_from_db()
        self.assertEqual(self.carne.costo, D('62'))
        e = Egreso.objects.get()
        self.assertEqual((e.monto, e.categoria, e.proveedor, e.comprobante), (D('188.00'), 'insumos', 'Mercado', '123'))
        self.assertIsNotNone(e.turno)
        self.assertEqual(Movimiento.objects.filter(tipo='compra').first().nota, 'Compra · Mercado · N° 123')

    def test_compra_sin_egreso_y_errores_no_mueven_nada(self):
        from ..models import Egreso
        r = self.compra([(self.carne.pk, '0', '60'), (self.huevo.pk, '10', '')])
        self.assertContains(r, 'la cantidad debe ser mayor a 0')
        self.assertEqual(stock(self.huevo), D('0'))
        r = self.compra([(self.carne.pk, '1', '9999')], egreso='on', metodo='caja')
        self.assertContains(r, 'En la caja solo hay 500.00')
        self.assertEqual(stock(self.carne), D('0'))
        self.compra([(self.huevo.pk, '10', '')])
        self.assertEqual(stock(self.huevo), D('10'))
        self.assertFalse(Egreso.objects.exists())

    def test_conteo_de_todo_ajusta_solo_lo_escrito(self):
        self.comprar(self.carne, '5')
        self.comprar(self.huevo, '10')
        r = self.client.post(reverse('inventario_conteo'), {f'c{self.carne.pk}': '4,5', f'c{self.huevo.pk}': ''})
        self.assertRedirects(r, reverse('inventario'))
        self.assertEqual((stock(self.carne), stock(self.huevo)), (D('4.5'), D('10')))
        r = self.client.post(reverse('inventario_conteo'), {f'c{self.carne.pk}': 'abc'})
        self.assertContains(r, 'Revisa las cantidades de: Carne')

    def test_lista_de_compras_sugiere_hasta_el_doble_del_minimo(self):
        self.comprar(self.carne, '1')
        Existencia.objects.filter(insumo=self.carne).update(minimo=D('3'))
        r = self.client.get(reverse('lista_compras'))
        self.assertContains(r, 'Carne')
        self.assertEqual(r.context['filas'][0][1], D('5'))
        self.assertEqual(r.context['total'], D('300.00'))
        r = self.client.get(reverse('inventario_compra') + '?lista=1')
        self.assertEqual(r.context['filas'], [(self.carne.pk, '5', '60')])

    def test_platos_que_se_acaban_pronto(self):
        self.comprar(self.carne, '1')
        self.comprar(self.huevo, '3')
        r = self.client.get(reverse('inventario'))
        self.assertIn((self.lomo, 3), r.context['porciones'])


class DescartablesReventaProveedoresTests(InventarioBase):
    def setUp(self):
        super().setUp()
        self.usuario('Caja')
        self.taper = Insumo.objects.create(nombre='Táper', unidad='u', costo=D('1'), tipo='descartable')
        RecetaLinea.objects.create(plato=self.lomo, insumo=self.taper, cantidad=D('1'), solo_llevar=True)
        self.comprar(self.carne, '5')
        self.comprar(self.huevo, '10')
        self.comprar(self.taper, '10')

    def test_descartable_solo_se_gasta_al_llevar(self):
        mesa = Pedido.objects.create(mesa=self.mesa)
        a = PedidoItem.objects.create(pedido=mesa, plato=self.lomo, cantidad=2)
        b = PedidoItem.objects.create(pedido=mesa, plato=self.lomo, cantidad=1, para_llevar=True, nota='x')
        self.client.post(reverse('enviar_a_cocina', args=[mesa.pk]))
        self.assertEqual((stock(self.taper), stock(self.huevo)), (D('9'), D('7')))  # solo el de llevar usa táper
        delivery = Pedido.objects.create(tipo=Pedido.Tipo.DELIVERY, direccion='Calle 1', cliente='Ana')
        PedidoItem.objects.create(pedido=delivery, plato=self.lomo, cantidad=2)
        self.client.post(reverse('enviar_a_cocina', args=[delivery.pk]))
        self.assertEqual(stock(self.taper), D('7'))
        self.assertEqual(self.lomo.costo, D('13.20'))  # el táper no suma al costo de comer en el local

    def test_venta_rapida_para_llevar_gasta_descartable(self):
        self.client.post(reverse('venta'), {'linea': [f'{self.lomo.pk}:1'], 'metodo_pago': 'efectivo', 'monto_recibido': '100'})
        self.assertEqual(stock(self.taper), D('10'))
        self.client.post(reverse('venta'), {'linea': [f'{self.lomo.pk}:2'], 'metodo_pago': 'efectivo', 'monto_recibido': '100', 'llevar': 'on'})
        self.assertEqual(stock(self.taper), D('8'))
        self.assertTrue(Pedido.objects.order_by('-pk').first().items.get().para_llevar)

    def test_sin_taper_se_puede_comer_en_el_local(self):
        from ..stock import platos_sin_stock
        Existencia.objects.filter(insumo=self.taper).update(cantidad=0)
        self.assertNotIn(self.lomo.pk, platos_sin_stock())

    def test_reventa_crea_el_producto_en_la_carta_y_muestra_ganancia(self):
        self.admin()
        r = self.client.post(reverse('insumo_nuevo'), {'nombre': 'Coca Cola 2L', 'tipo': 'reventa', 'unidad': 'u', 'costo': '11',
                                                       'precio_venta': '16', 'categoria_carta': self.lomo.categoria_id, 'activo': 'on', 'minimo': '6'})
        self.assertRedirects(r, reverse('inventario'))
        coca = Insumo.objects.get(nombre='Coca Cola 2L')
        self.assertEqual((coca.plato_venta.nombre, coca.plato_venta.precio), ('Coca Cola 2L', D('16')))
        self.assertEqual(coca.plato_venta.receta.get().cantidad, D('1'))
        inv = self.client.get(reverse('inventario'))
        self.assertContains(inv, 'gana 5,00 c/u')
        # editar: cambia el precio del mismo producto, no crea otro
        self.client.post(reverse('insumo_editar', args=[coca.pk]), {'nombre': 'Coca Cola 2L', 'tipo': 'reventa', 'unidad': 'u', 'costo': '11',
                                                                     'precio_venta': '17', 'plato_existente': coca.plato_venta_id, 'activo': 'on'})
        coca.refresh_from_db()
        self.assertEqual((coca.plato_venta.precio, Plato.objects.filter(nombre='Coca Cola 2L').count()), (D('17'), 1))

    def test_reventa_pide_precio(self):
        self.admin()
        r = self.client.post(reverse('insumo_nuevo'), {'nombre': 'Fanta', 'tipo': 'reventa', 'unidad': 'u', 'costo': '5', 'activo': 'on'})
        self.assertContains(r, 'Pon el precio al que se vende')

    def test_proveedor_historial_y_pedido_por_whatsapp(self):
        from ..models import Proveedor
        prov = Proveedor.objects.create(nombre='Embol', rubro='refrescos', telefono='70011122', contacto='Don Luis')
        self.huevo.proveedor = prov
        self.huevo.save()
        Existencia.objects.filter(insumo=self.huevo).update(cantidad=D('2'), minimo=D('6'))
        r = self.client.post(reverse('inventario_compra'), {'insumo': [self.huevo.pk], 'cantidad': ['12'], 'costo': ['1,5'], 'proveedor': prov.pk})
        self.assertRedirects(r, reverse('inventario'))
        m = Movimiento.objects.filter(tipo='compra', proveedor=prov).get()
        self.assertEqual(m.nota, 'Compra · Embol')
        ficha = self.client.get(reverse('proveedor', args=[prov.pk]))
        self.assertEqual(ficha.context['gasto_mes'], D('18.00'))
        Existencia.objects.filter(insumo=self.huevo).update(cantidad=D('2'))
        lista = self.client.get(reverse('lista_compras'))
        prov_g, filas, _, wa = lista.context['grupos'][0]
        self.assertEqual(prov_g, prov)
        self.assertIn('https://wa.me/59170011122?text=Hola%20Don%20Luis', wa)
        self.assertIn('10%20u%20de%20Huevo', wa)

    def test_uso_semanal_y_dias_que_alcanza(self):
        pedido = Pedido.objects.create(mesa=self.mesa)
        PedidoItem.objects.create(pedido=pedido, plato=self.lomo, cantidad=7)
        self.client.post(reverse('enviar_a_cocina', args=[pedido.pk]))
        r = self.client.get(reverse('inventario'))
        huevo = next(i for i in r.context['insumos'] if i.pk == self.huevo.pk)
        self.assertEqual((huevo.semana, huevo.dias), (D('7'), 3))
