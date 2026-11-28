"""Facturación SIN: CUF, literal, modo práctica, envío al SIN (simulado), rechazos, sin conexión y anulación."""
import base64
import gzip
import hashlib
import re
import urllib.error
from datetime import datetime
from decimal import Decimal
from unittest import mock

from django.urls import reverse

from .. import siat, tenant
from ..models import Catalogo, CuentaCorreo, DatosFacturacion, Empresa, Factura, Pago, Pedido, PedidoItem, Plan, Sucursal
from .base import Base


def respuesta(cuerpo):
    return (f'<S:Envelope xmlns:S="http://schemas.xmlsoap.org/soap/envelope/"><S:Body>'
            f'<ns2:r xmlns:ns2="https://siat.impuestos.gob.bo/">{cuerpo}</ns2:r></S:Body></S:Envelope>').encode()


class SinSimulado:
    """Responde como el SIN según la operación pedida y guarda lo enviado."""

    def __init__(self, estado_recepcion='908', caido=False, estado_paquete='908', observaciones=''):
        self.estado_recepcion, self.caido, self.llamadas = estado_recepcion, caido, []
        self.estado_paquete, self.observaciones = estado_paquete, observaciones

    def __call__(self, url, cuerpo, cabeceras, timeout=25):
        op = re.search(r'<siat:(\w+)', cuerpo).group(1)
        self.llamadas.append((op, url, cuerpo, cabeceras))
        if self.caido:
            raise urllib.error.URLError('sin internet')
        if op == 'cuis':
            return respuesta('<RespuestaCuis><codigo>C2FC4A91</codigo><fechaVigencia>2027-11-27T10:00:00.000-04:00</fechaVigencia><transaccion>true</transaccion></RespuestaCuis>')
        if op == 'cufd':
            return respuesta('<RespuestaCufd><codigo>BQUFDCUFD123</codigo><codigoControl>A19E23EF34124CD</codigoControl>'
                             '<direccion>Calle 1</direccion><fechaVigencia>2099-01-01T00:00:00.000-04:00</fechaVigencia><transaccion>true</transaccion></RespuestaCufd>')
        if op == 'recepcionFactura':
            if self.estado_recepcion == '908':
                return respuesta('<RespuestaServicioFacturacion><codigoDescripcion>VALIDADA</codigoDescripcion><codigoEstado>908</codigoEstado>'
                                 '<codigoRecepcion>REC-777</codigoRecepcion><transaccion>true</transaccion></RespuestaServicioFacturacion>')
            return respuesta('<RespuestaServicioFacturacion><codigoDescripcion>RECHAZADA</codigoDescripcion><codigoEstado>902</codigoEstado>'
                             '<mensajesList><codigo>1037</codigo><descripcion>NIT INEXISTENTE</descripcion></mensajesList>'
                             '<transaccion>false</transaccion></RespuestaServicioFacturacion>')
        if op == 'anulacionFactura':
            return respuesta('<RespuestaServicioFacturacion><codigoEstado>905</codigoEstado><transaccion>true</transaccion></RespuestaServicioFacturacion>')
        if op == 'registroEventoSignificativo':
            return respuesta('<RespuestaListaEventos><codigoRecepcionEventoSignificativo>EV-55</codigoRecepcionEventoSignificativo><transaccion>true</transaccion></RespuestaListaEventos>')
        if op == 'recepcionPaqueteFactura':
            return respuesta('<RespuestaServicioFacturacion><codigoEstado>901</codigoEstado><codigoRecepcion>PAQ-9</codigoRecepcion><transaccion>true</transaccion></RespuestaServicioFacturacion>')
        if op == 'validacionRecepcionPaqueteFactura':
            return respuesta(f'<RespuestaServicioFacturacion><codigoEstado>{self.estado_paquete}</codigoEstado>{self.observaciones}<transaccion>true</transaccion></RespuestaServicioFacturacion>')
        if op == 'verificarComunicacion':
            return respuesta('<RespuestaComunicacion><transaccion>true</transaccion></RespuestaComunicacion>')
        if op.startswith('sincronizar'):
            return respuesta('<RespuestaListaParametricas><listaCodigos><codigoClasificador>1</codigoClasificador><descripcion>EFECTIVO</descripcion></listaCodigos>'
                             '<listaCodigos><codigoClasificador>2</codigoClasificador><descripcion>TARJETA</descripcion></listaCodigos></RespuestaListaParametricas>')
        raise AssertionError(op)


class AlgoritmosTests(Base):
    def test_cuf_igual_al_ejemplo_del_sin(self):
        fecha = datetime(2019, 1, 13, 16, 37, 21, 231000)
        cuf = siat.generar_cuf('123456789', fecha, 0, 1, 0, 'A19E23EF34124CD', modalidad=1)
        self.assertEqual(cuf, '8727F63A15F8976591FDDE5B387C5D015A29E06A1A19E23EF34124CD')

    def test_monto_literal(self):
        for monto, texto in [('45.50', 'Cuarenta y cinco 50/100 Bolivianos'), ('21', 'Veintiuno 00/100 Bolivianos'),
                             ('100', 'Cien 00/100 Bolivianos'), ('1000', 'Mil 00/100 Bolivianos'),
                             ('251731.05', 'Doscientos cincuenta y un mil setecientos treinta y uno 05/100 Bolivianos'),
                             ('1250300', 'Un millón doscientos cincuenta mil trescientos 00/100 Bolivianos')]:
            self.assertEqual(siat.literal(Decimal(monto)), texto)


class FacturacionBase(Base):
    def setUp(self):
        super().setUp()
        self.datos = DatosFacturacion.objects.create(
            sucursal=self.sucursal, activo=True, practica=True, nit='1020304050', razon_social='RESTO SRL', direccion='Av. 6 de Agosto',
            actividad_economica='561000', codigo_producto_sin='63311', codigo_sistema='ABC123')
        self.cajera = self.usuario('Caja')

    def cobrar(self, factura=True, **extra):
        pedido = Pedido.objects.create(mesa=self.mesa)
        item = PedidoItem.objects.create(pedido=pedido, plato=self.lomo, cantidad=2)
        datos = {'metodo_pago': 'efectivo', 'items': [item.pk], 'liberar': 'on'}
        if factura:
            datos.update({'fac-quiere': 'on', 'fac-tipo_documento': '5', 'fac-numero_documento': '7654321',
                          'fac-razon_social': 'Juan Perez', **extra})
        return pedido, self.client.post(reverse('cobrar', args=[pedido.pk]), datos)

    def en_linea(self, sin):
        self.datos.practica = False
        self.datos.guardar_token('tok-123')
        self.datos.save()
        p = mock.patch.object(siat, '_post', side_effect=sin)
        p.start()
        self.addCleanup(p.stop)


class PracticaTests(FacturacionBase):
    def test_codigo_sin_por_plato(self):
        self.lomo.codigo_producto_sin = '99100'
        self.lomo.save()
        self.cobrar()
        xml = Factura.objects.get().xml
        self.assertIn('<codigoProductoSin>99100</codigoProductoSin>', xml)
        self.assertNotIn('<codigoProductoSin>63311</codigoProductoSin>', xml)

    def test_cobrar_con_factura_de_practica(self):
        pedido, r = self.cobrar()
        f = Factura.objects.get()
        self.assertRedirects(r, reverse('factura', args=[f.pk]) + '?imprimir=1', fetch_redirect_response=False)
        self.assertEqual((f.numero, f.estado, f.razon_social, f.numero_documento, f.monto), (1, 'practica', 'JUAN PEREZ', '7654321', Decimal('65.00')))
        self.assertIn('<nitEmisor>1020304050</nitEmisor>', f.xml)
        self.assertIn('<codigoProductoSin>63311</codigoProductoSin>', f.xml)
        self.assertIn('<subTotal>65.00</subTotal>', f.xml)
        pagina = self.client.get(reverse('factura', args=[f.pk]))
        self.assertContains(pagina, 'SIN VALIDEZ FISCAL')
        self.assertContains(pagina, 'Sesenta y cinco 00/100 Bolivianos')
        self.assertContains(pagina, '<svg')  # el QR

    def test_sin_pedir_factura_sale_el_recibo(self):
        pedido, r = self.cobrar(factura=False)
        self.assertFalse(Factura.objects.exists())
        self.assertRedirects(r, reverse('recibo', args=[pedido.pagos.get().pk]) + '?imprimir=1', fetch_redirect_response=False)

    def test_sin_datos_del_cliente_es_s_n(self):
        self.cobrar(**{'fac-numero_documento': '', 'fac-razon_social': ''})
        f = Factura.objects.get()
        self.assertEqual((f.razon_social, f.numero_documento), ('S/N', '0'))

    def test_numeracion_correlativa_por_sucursal(self):
        self.cobrar()
        self.cobrar()
        self.assertEqual(list(Factura.objects.order_by('numero').values_list('numero', flat=True)), [1, 2])
        norte = Sucursal.objects.create(empresa=self.empresa, nombre='Norte', plan=self.sucursal.plan)
        with tenant.en_sucursal(norte):
            self.assertFalse(Factura.objects.exists())

    def test_venta_rapida_con_factura(self):
        r = self.client.post(reverse('venta'), {'linea': [f'{self.chicha.pk}:2'], 'metodo_pago': 'efectivo', 'fac-quiere': 'on',
                                               'fac-tipo_documento': '1', 'fac-numero_documento': '123', 'fac-razon_social': 'Ana'})
        f = Factura.objects.get()
        self.assertIn('volver=venta', r.url)
        self.assertEqual(f.monto, Decimal('16.00'))

    def test_facturar_desde_el_recibo(self):
        pedido, _ = self.cobrar(factura=False)
        pago = pedido.pagos.get()
        self.assertContains(self.client.get(reverse('recibo', args=[pago.pk])), 'Facturar este cobro')
        self.client.post(reverse('facturar_pago', args=[pago.pk]), {'fac-quiere': 'on', 'fac-tipo_documento': '1', 'fac-numero_documento': '55',
                                                                   'fac-razon_social': 'Beto'})
        self.assertEqual(Pago.objects.get(pk=pago.pk).factura.razon_social, 'BETO')

    def test_ci_con_letras_rechazado_y_no_cobra(self):
        pedido, r = self.cobrar(**{'fac-tipo_documento': '1', 'fac-numero_documento': '12ab'})
        self.assertFalse(pedido.pagos.exists())

    def test_anular_practica(self):
        self.cobrar()
        f = Factura.objects.get()
        self.assertIsNone(self.client.get(reverse('factura', args=[f.pk])).context['anular_form'])  # la cajera no anula
        self.admin()
        self.client.post(reverse('factura_anular', args=[f.pk]), {'motivo': '1', 'detalle': ''})
        f.refresh_from_db()
        self.assertEqual((f.estado, f.motivo_anulacion), ('anulada', 'Factura mal emitida'))

    def test_plan_sin_facturacion(self):
        self.sucursal.plan = Plan.objects.get(nombre='Estándar')
        self.sucursal.save()
        pedido, r = self.cobrar()
        self.assertFalse(Factura.objects.exists())
        self.assertEqual(self.client.get(reverse('facturas')).status_code, 403)

    def test_factura_de_otra_sucursal_no_se_ve(self):
        self.cobrar()
        otra = Sucursal.objects.create(empresa=Empresa.objects.create(nombre='O', slug='o'), nombre='X', plan=self.sucursal.plan)
        f = Factura.objects.get()
        with tenant.en_sucursal(otra):
            self.assertFalse(Factura.objects.filter(pk=f.pk).exists())
        self.assertEqual(self.client.get(reverse('factura', args=[f.pk])).status_code, 200)


class EnLineaTests(FacturacionBase):
    def test_emite_y_el_sin_la_valida(self):
        sin = SinSimulado()
        self.en_linea(sin)
        self.cobrar()
        f = Factura.objects.get()
        self.assertEqual((f.estado, f.codigo_recepcion, f.cufd), ('validada', 'REC-777', 'BQUFDCUFD123'))
        self.assertTrue(f.cuf.endswith('A19E23EF34124CD'))
        self.assertEqual([op for op, *_ in sin.llamadas], ['cuis', 'cufd', 'recepcionFactura'])
        _, url, cuerpo, cabeceras = sin.llamadas[-1]
        self.assertEqual(cabeceras['apikey'], 'TokenApi tok-123')
        self.assertTrue(url.endswith('/ServicioFacturacionCompraVenta'))
        archivo = base64.b64decode(re.search(r'<archivo>(.+?)</archivo>', cuerpo).group(1))
        self.assertEqual(re.search(r'<hashArchivo>(\w+)</hashArchivo>', cuerpo).group(1), hashlib.sha256(archivo).hexdigest())
        self.assertIn(f'<cuf>{f.cuf}</cuf>', gzip.decompress(archivo).decode())
        # El CUFD del día se reutiliza.
        self.cobrar()
        self.assertEqual([op for op, *_ in sin.llamadas][-1:], ['recepcionFactura'])
        self.assertEqual(len([1 for op, *_ in sin.llamadas if op == 'cufd']), 1)

    def test_rechazada_muestra_el_motivo(self):
        self.en_linea(SinSimulado(estado_recepcion='902'))
        pedido, r = self.cobrar()
        f = Factura.objects.get()
        self.assertEqual(f.estado, 'rechazada')
        self.assertIn('NIT INEXISTENTE', f.mensajes)
        self.assertTrue(pedido.pagos.exists())  # el cobro vale igual

    def ops(self, sin):
        return [op for op, *_ in sin.llamadas]

    def test_sin_conexion_factura_fuera_de_linea_y_se_envia_en_paquete(self):
        import io
        import tarfile
        from ..models import EventoSignificativo
        sin = SinSimulado()
        self.en_linea(sin)
        self.cobrar()  # en línea: obtiene el CUFD
        sin.caido = True
        pedido, r = self.cobrar()
        f = Factura.objects.get(numero=2)
        self.assertEqual((f.estado, f.fuera_de_linea), ('pendiente', True))
        self.assertEqual(str(int(f.cuf[:-len('A19E23EF34124CD')], 16)).zfill(54)[35], '2')  # tipo de emisión 2 en el CUF
        self.assertIn(f'<cuf>{f.cuf}</cuf>', f.xml)
        ev = EventoSignificativo.objects.get()
        self.assertEqual((ev.estado, ev.cufd_evento, list(ev.facturas.all())), ('abierto', 'BQUFDCUFD123', [f]))
        self.cobrar()  # otra más en el mismo evento
        self.assertEqual(ev.facturas.count(), 2)
        self.assertContains(self.client.get(reverse('facturas')), 'emitidas sin conexión')
        sin.caido = False
        self.client.post(reverse('contingencia_enviar'))
        self.assertEqual(self.ops(sin)[-3:], ['registroEventoSignificativo', 'recepcionPaqueteFactura', 'validacionRecepcionPaqueteFactura'])
        paquete = sin.llamadas[-2][2]
        self.assertIn('<codigoEvento>EV-55</codigoEvento>', paquete)
        self.assertIn('<cantidadFacturas>2</cantidadFacturas>', paquete)
        archivo = base64.b64decode(re.search(r'<archivo>(.+?)</archivo>', paquete).group(1))
        self.assertEqual(re.search(r'<hashArchivo>(\w+)</hashArchivo>', paquete).group(1), hashlib.sha256(archivo).hexdigest())
        with tarfile.open(fileobj=io.BytesIO(archivo), mode='r:gz') as tar:
            self.assertEqual(tar.getnames(), ['factura_2.xml', 'factura_3.xml'])
        self.assertEqual(list(Factura.objects.order_by('numero').values_list('estado', flat=True)), ['validada'] * 3)
        ev.refresh_from_db()
        self.assertEqual((ev.estado, ev.codigo_evento, ev.codigo_recepcion), ('cerrado', 'EV-55', 'PAQ-9'))

    def test_sin_cufd_vigente_usa_el_ultimo_y_emite_fuera_de_linea(self):
        from django.utils import timezone
        from ..models import Cufd
        sin = SinSimulado(caido=True)
        self.en_linea(sin)
        self.datos.cuis = 'C2'
        self.datos.save()
        Cufd.objects.create(codigo='VIEJO', codigo_control='ABC', vence=timezone.now() - timezone.timedelta(hours=1))
        self.cobrar()
        f = Factura.objects.get()
        self.assertEqual((f.estado, f.cufd, f.fuera_de_linea), ('pendiente', 'VIEJO', True))
        self.assertTrue(f.cuf.endswith('ABC'))

    def test_paquete_con_una_observada(self):
        sin = SinSimulado(estado_paquete='904', observaciones='<mensajesList><codigo>1001</codigo><descripcion>NIT INVALIDO</descripcion><numeroArchivo>0</numeroArchivo></mensajesList>')
        self.en_linea(sin)
        self.cobrar()
        sin.caido = True
        self.cobrar()
        self.cobrar()
        sin.caido = False
        self.client.post(reverse('contingencia_enviar'))
        self.assertEqual(list(Factura.objects.order_by('numero').values_list('estado', flat=True)), ['validada', 'rechazada', 'validada'])
        self.assertIn('NIT INVALIDO', Factura.objects.get(numero=2).mensajes)

    def test_paquete_aun_en_validacion_se_reintenta(self):
        sin = SinSimulado(estado_paquete='901')
        self.en_linea(sin)
        self.cobrar()
        sin.caido = True
        self.cobrar()
        sin.caido = False
        r = self.client.post(reverse('contingencia_enviar'), follow=True)
        self.assertContains(r, 'aún las está validando')
        self.assertEqual(Factura.objects.get(numero=2).estado, 'pendiente')
        sin.estado_paquete = '908'
        self.client.post(reverse('contingencia_enviar'))
        self.assertEqual(Factura.objects.get(numero=2).estado, 'validada')
        self.assertEqual(self.ops(sin).count('registroEventoSignificativo'), 1)  # no se registra dos veces

    def test_sigue_sin_conexion_al_enviar(self):
        sin = SinSimulado()
        self.en_linea(sin)
        self.cobrar()
        sin.caido = True
        self.cobrar()
        from ..models import Cufd
        Cufd.objects.update(vence='2000-01-01T00:00Z')  # obliga a pedir CUFD nuevo
        r = self.client.post(reverse('contingencia_enviar'), follow=True)
        self.assertContains(r, 'vuelve a intentar')
        self.assertEqual(Factura.objects.get(numero=2).estado, 'pendiente')

    def test_si_no_hay_cufd_cobra_sin_factura(self):
        self.en_linea(SinSimulado(caido=True))
        pedido, r = self.cobrar()
        self.assertTrue(pedido.pagos.exists())
        self.assertFalse(Factura.objects.exists())
        self.assertIn(reverse('recibo', args=[pedido.pagos.get().pk]), r.url)
        self.assertEqual(DatosFacturacion.objects.get().ultimo_numero, 0)  # no se gastó un número

    def test_anular_en_el_sin(self):
        sin = SinSimulado()
        self.en_linea(sin)
        self.cobrar()
        self.admin()
        f = Factura.objects.get()
        self.client.post(reverse('factura_anular', args=[f.pk]), {'motivo': '3'})
        f.refresh_from_db()
        self.assertEqual(f.estado, 'anulada')
        self.assertIn('<codigoMotivo>3</codigoMotivo>', sin.llamadas[-1][2])

    def test_qr_confirmado_emite_la_factura(self):
        from .. import pagos_qr
        self.en_linea(SinSimulado())
        cuenta = CuentaCorreo.objects.create(sucursal=self.sucursal, activo=True, correo='c@gmail.com', remitentes='bcp.com.bo')
        cuenta.guardar_clave('abcdefghijklmnop')
        cuenta.save()
        with mock.patch.object(pagos_qr, 'leer_correos', return_value=[]):
            pedido, r = self.cobrar(metodo_pago='qr')
        cobro = pedido.pagos.none()
        from ..models import CobroQR
        cobro = CobroQR.objects.get()
        self.client.post(reverse('qr_confirmar', args=[cobro.pk]))
        self.assertEqual(Factura.objects.get().estado, 'validada')


class ConfigurarTests(FacturacionBase):
    def test_configurar_token_cifrado_y_sincronizar(self):
        self.admin()
        r = self.client.post(reverse('facturacion_configurar'), {
            'activo': 'on', 'ambiente': 2, 'nit': '1020304050', 'razon_social': 'RESTO SRL', 'municipio': 'La Paz',
            'codigo_sistema': 'ABC', 'codigo_sucursal': 0, 'codigo_punto_venta': 0, 'actividad_economica': '561000',
            'codigo_producto_sin': '63311', 'unidad_medida': 58, 'url_servicios': 'https://pilotosiatservicios.impuestos.gob.bo/v2/',
            'url_qr': 'https://pilotosiat.impuestos.gob.bo/consulta/QR', 'token': ''})
        self.assertContains(r, 'Token delegado')  # sin práctica exige token
        datos = {'activo': 'on', 'ambiente': 2, 'nit': '1020304050', 'razon_social': 'RESTO SRL', 'municipio': 'La Paz',
                 'codigo_sistema': 'ABC', 'codigo_sucursal': 0, 'codigo_punto_venta': 0, 'actividad_economica': '561000',
                 'codigo_producto_sin': '63311', 'unidad_medida': 58, 'url_servicios': 'https://pilotosiatservicios.impuestos.gob.bo/v2/',
                 'url_qr': 'https://pilotosiat.impuestos.gob.bo/consulta/QR', 'token': 'mi-token-secreto'}
        self.client.post(reverse('facturacion_configurar'), datos)
        d = DatosFacturacion.objects.get()
        self.assertEqual(d.token, 'mi-token-secreto')
        self.assertNotIn('mi-token', d.token_cifrado)
        with mock.patch.object(siat, '_post', side_effect=SinSimulado()):
            self.client.post(reverse('facturacion_configurar'), {'accion': 'sincronizar'})
        self.assertEqual(Catalogo.objects.filter(tipo='metodo').count(), 2)

    def test_solo_admin(self):
        self.assertEqual(self.client.get(reverse('facturacion_configurar')).status_code, 403)
