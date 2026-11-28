"""Inventario y recetas: las ventas descuentan insumos; compras, mermas y conteos; stock por sucursal."""
from decimal import Decimal

from django.urls import reverse

from .. import tenant
from ..models import Empresa, Existencia, Insumo, Movimiento, Pedido, PedidoItem, Plan, RecetaLinea, Sucursal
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
    def test_cobro_en_caja_descuenta_segun_receta(self):
        self.usuario('Caja')
        self.comprar(self.carne, '5')
        pedido = Pedido.objects.create(mesa=self.mesa)
        item = PedidoItem.objects.create(pedido=pedido, plato=self.lomo, cantidad=2)
        PedidoItem.objects.create(pedido=pedido, plato=self.chicha)  # sin receta: no descuenta nada
        self.client.post(reverse('cobrar', args=[pedido.pk]), {'metodo_pago': 'efectivo', 'items': [item.pk, item.pk + 1]})
        self.assertEqual((stock(self.carne), stock(self.huevo)), (D('4.6'), D('-2')))  # el stock puede quedar negativo: se vende igual
        venta = Movimiento.objects.get(insumo=self.carne, tipo='venta')
        self.assertEqual((venta.cantidad, venta.saldo, venta.pago, venta.nota), (D('-0.4'), D('4.6'), pedido.pagos.get(), f'Recibo #{pedido.pagos.get().pk}'))

    def test_venta_rapida_descuenta(self):
        self.usuario('Caja')
        self.client.post(reverse('venta'), {'linea': [f'{self.lomo.pk}:3'], 'metodo_pago': 'efectivo'})
        self.assertEqual(stock(self.huevo), D('-3'))

    def test_plan_sin_inventario_no_descuenta_ni_muestra_la_pantalla(self):
        self.sucursal.plan = Plan.objects.get(nombre='Emprendedor')
        self.sucursal.save()
        self.usuario('Caja')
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
