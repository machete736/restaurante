"""Pagos QR verificados leyendo el correo (IMAP simulado)."""
import uuid
from datetime import timedelta
from decimal import Decimal
from email.message import EmailMessage
from email.utils import format_datetime
from unittest import mock

from django.urls import reverse
from django.utils import timezone

from .. import pagos_qr, tenant
from ..models import (CobroQR, CorreoLeido, CuentaCorreo, Empresa, Pago, Pedido, PedidoItem, Plan, Sucursal, Turno)
from ..pagos_qr import a_decimal, analizar, firma_valida
from .base import Base

Item = PedidoItem.Estado


def aviso(monto='50,00', glosa='', de='notificaciones@bcp.com.bo', firma='bcp.com.bo', cuando=None, mid=None, html=False):
    m = EmailMessage()
    m['From'] = f'BCP <{de}>'
    m['Subject'] = 'Recibiste un pago QR'
    m['Date'] = format_datetime(cuando or timezone.now())
    m['Message-ID'] = mid or f'<{uuid.uuid4().hex}@banco>'
    if firma:
        m['Authentication-Results'] = (f'mx.google.com; dkim=pass header.i=@{firma} header.s=s1; spf=pass; '
                                       f'dmarc=pass (p=REJECT) header.from={firma}')
    cuerpo = f'Hola, recibiste un pago QR de Bs {monto}.\nOriginante: JUAN PEREZ\nGlosa: {glosa}\n'
    if html:
        m.set_content(f'<html><body><p>Recibiste <b>Bs {monto}</b></p><p>Originante: JUAN PEREZ</p><p>Glosa: {glosa}</p></body></html>', subtype='html')
    else:
        m.set_content(cuerpo)
    return m


class LecturaTests(Base):
    def test_montos_en_varios_formatos(self):
        for texto, valor in [('50', '50.00'), ('50,00', '50.00'), ('50.00', '50.00'), ('1.234,50', '1234.50'),
                             ('1,234.50', '1234.50'), ('1.500', '1500.00'), ('12,5', '12.50')]:
            self.assertEqual(a_decimal(texto), Decimal(valor), texto)

    def test_lee_monto_pagador_y_glosa(self):
        for html in (False, True):
            d = analizar(aviso('45,50', glosa='482 almuerzo', html=html))
            self.assertEqual((d['monto'], d['pagador'], d['glosa'], d['remitente']),
                             (Decimal('45.50'), 'JUAN PEREZ', '482 almuerzo', 'notificaciones@bcp.com.bo'), html)

    def test_firma_solo_la_de_google_y_del_mismo_dominio(self):
        self.assertTrue(firma_valida(aviso(), 'bcp.com.bo'))
        self.assertFalse(firma_valida(aviso(firma=None), 'bcp.com.bo'))
        self.assertFalse(firma_valida(aviso(firma='estafa.com'), 'bcp.com.bo'))
        falso = aviso(firma=None)
        falso['Authentication-Results'] = 'mx.otro.com; dkim=pass header.i=@bcp.com.bo'  # no la agregó Google
        self.assertFalse(firma_valida(falso, 'bcp.com.bo'))

    def test_correo_que_no_es_pago_no_tiene_monto(self):
        m = EmailMessage()
        m['From'] = 'promo@bcp.com.bo'
        m['Subject'] = 'Novedades'
        m.set_content('Conoce nuestros nuevos horarios de atención.')
        self.assertIsNone(analizar(m)['monto'])


class QRBase(Base):
    def setUp(self):
        super().setUp()
        self.cajera = self.usuario('Caja')
        self.cuenta = CuentaCorreo.objects.create(sucursal=self.sucursal, activo=True, correo='caja@gmail.com',
                                                  remitentes='bcp.com.bo')
        self.cuenta.guardar_clave('abcd efgh ijkl mnop')
        self.cuenta.save()
        self.correos = []
        p = mock.patch.object(pagos_qr, 'leer_correos', side_effect=lambda *a, **k: list(self.correos))
        self.leer = p.start()
        self.addCleanup(p.stop)

    def pedido_qr(self, cantidad=1):
        pedido = Pedido.objects.create(mesa=self.mesa)
        item = PedidoItem.objects.create(pedido=pedido, plato=self.lomo, cantidad=cantidad)
        r = self.client.post(reverse('cobrar', args=[pedido.pk]), {'metodo_pago': 'qr', 'items': [item.pk], 'liberar': 'on'})
        cobro = CobroQR.objects.latest('pk')
        self.assertRedirects(r, reverse('qr_esperar', args=[cobro.pk]))
        return pedido, cobro

    def consultar(self, cobro):
        CuentaCorreo.objects.update(ultimo_chequeo=None)  # sin esperar los 5 s entre lecturas
        return self.client.get(reverse('qr_estado', args=[cobro.pk])).json()


class FlujoQRTests(QRBase):
    def test_clave_guardada_cifrada(self):
        self.assertNotIn('abcd', self.cuenta.clave_cifrada)
        self.assertEqual(CuentaCorreo.objects.get().clave, 'abcdefghijklmnop')

    def test_cobro_de_mesa_se_confirma_solo_con_el_aviso(self):
        pedido, cobro = self.pedido_qr()
        self.assertFalse(Pago.objects.exists())  # aún no: se espera el aviso
        self.assertContains(self.client.get(reverse('qr_esperar', args=[cobro.pk])), cobro.codigo)
        self.assertEqual(self.consultar(cobro)['estado'], 'esperando')
        self.correos = [aviso('32,50')]
        d = self.consultar(cobro)
        self.assertEqual((d['estado'], d['automatico']), ('confirmado', True))
        pago = Pago.objects.get()
        self.assertEqual((pago.metodo, pago.monto, pago.cobrado_por), ('qr', Decimal('32.50'), self.cajera))
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.PAGADO)
        self.assertEqual(pedido.items.get().estado, Item.EN_COCINA)
        self.assertEqual(CorreoLeido.objects.get().cobro, CobroQR.objects.get())
        self.assertEqual(d['recibo'], reverse('recibo', args=[pago.pk]) + '?imprimir=1')

    def test_venta_rapida_con_qr(self):
        r = self.client.post(reverse('venta'), {'linea': [f'{self.chicha.pk}:2'], 'metodo_pago': 'qr'})
        cobro = CobroQR.objects.get()
        self.assertRedirects(r, reverse('qr_esperar', args=[cobro.pk]))
        self.correos = [aviso('16')]
        d = self.consultar(cobro)
        self.assertEqual(d['estado'], 'confirmado')
        self.assertIn('volver=venta', d['recibo'])
        self.assertEqual(Pago.objects.get().pedido.tipo, Pedido.Tipo.MOSTRADOR)

    def test_un_aviso_confirma_un_solo_cobro(self):
        _, primero = self.pedido_qr()
        self.correos = [aviso('32,50')]
        self.consultar(primero)
        Pedido.objects.update(estado=Pedido.Estado.PAGADO)
        _, segundo = self.pedido_qr()
        self.assertEqual(self.consultar(segundo)['estado'], 'esperando')  # el mismo correo no sirve dos veces
        self.assertEqual(Pago.objects.count(), 1)

    def test_dos_cobros_del_mismo_monto_usa_el_codigo_de_la_glosa(self):
        _, a = self.pedido_qr()
        otra_mesa = type(self.mesa).objects.create(numero=2)
        p2 = Pedido.objects.create(mesa=otra_mesa)
        i2 = PedidoItem.objects.create(pedido=p2, plato=self.lomo)
        self.client.post(reverse('cobrar', args=[p2.pk]), {'metodo_pago': 'qr', 'items': [i2.pk]})
        b = CobroQR.objects.latest('pk')
        self.correos = [aviso('32,50')]  # sin código: no se adivina
        d = self.consultar(b)
        self.assertEqual(d['estado'], 'esperando')
        self.assertEqual(len(d['sin_asignar']), 1)
        self.correos.append(aviso('32,50', glosa=f'pago {b.codigo}'))
        self.assertEqual(self.consultar(b)['estado'], 'confirmado')
        self.assertEqual(CobroQR.objects.get(pk=a.pk).estado, 'esperando')
        # La cajera de A elige el aviso que quedó sin asignar.
        sin = CorreoLeido.objects.get(cobro__isnull=True)
        self.client.post(reverse('qr_confirmar', args=[a.pk]), {'aviso': sin.pk})
        self.assertEqual(CobroQR.objects.get(pk=a.pk).estado, 'confirmado')
        self.assertEqual(Pago.objects.count(), 2)

    def test_correo_falso_sin_firma_no_confirma(self):
        _, cobro = self.pedido_qr()
        self.correos = [aviso('32,50', firma=None), aviso('32,50', firma='estafa.com')]
        self.assertEqual(self.consultar(cobro)['estado'], 'esperando')
        CuentaCorreo.objects.update(exigir_firma=False)  # si el admin lo desactiva (no recomendado), sí
        self.assertEqual(self.consultar(cobro)['estado'], 'confirmado')

    def test_remitente_no_permitido_se_ignora(self):
        _, cobro = self.pedido_qr()
        self.correos = [aviso('32,50', de='alguien@gmail.com', firma='gmail.com')]
        self.assertEqual(self.consultar(cobro)['estado'], 'esperando')
        self.assertFalse(CorreoLeido.objects.exists())

    def test_aviso_anterior_al_cobro_no_sirve(self):
        _, cobro = self.pedido_qr()
        self.correos = [aviso('32,50', cuando=timezone.now() - timedelta(minutes=20))]
        self.assertEqual(self.consultar(cobro)['estado'], 'esperando')

    def test_monto_distinto_no_confirma(self):
        _, cobro = self.pedido_qr()
        self.correos = [aviso('30,00')]
        self.assertEqual(self.consultar(cobro)['estado'], 'esperando')

    def test_confirmar_a_mano_y_cancelar(self):
        _, cobro = self.pedido_qr()
        r = self.client.post(reverse('qr_confirmar', args=[cobro.pk]))
        cobro.refresh_from_db()
        self.assertEqual((cobro.estado, cobro.automatico, cobro.confirmado_por), ('confirmado', False, self.cajera))
        self.assertRedirects(r, reverse('recibo', args=[cobro.pago_id]) + '?imprimir=1', fetch_redirect_response=False)
        Pedido.objects.update(estado=Pedido.Estado.PAGADO)
        pedido, otro = self.pedido_qr()
        self.assertRedirects(self.client.post(reverse('qr_cancelar', args=[otro.pk])), reverse('cobrar', args=[pedido.pk]))
        self.correos = [aviso('32,50', glosa=otro.codigo)]
        self.assertEqual(self.consultar(otro)['estado'], 'cancelado')
        self.assertEqual(Pago.objects.count(), 1)

    def test_no_lee_el_correo_mas_de_una_vez_cada_5_segundos(self):
        _, cobro = self.pedido_qr()
        CuentaCorreo.objects.update(ultimo_chequeo=None)
        for _ in range(3):
            self.client.get(reverse('qr_estado', args=[cobro.pk]))
        self.assertEqual(self.leer.call_count, 1)

    def test_error_de_conexion_se_muestra(self):
        _, cobro = self.pedido_qr()
        self.leer.side_effect = OSError('sin internet')
        self.assertIn('sin internet', self.consultar(cobro)['error'])

    def test_caja_cerrada_al_confirmar(self):
        _, cobro = self.pedido_qr()
        Turno.objects.update(cerrado_en=timezone.now())
        self.correos = [aviso('32,50')]
        self.assertEqual(self.consultar(cobro)['estado'], 'esperando')
        r = self.client.post(reverse('qr_confirmar', args=[cobro.pk]), follow=True)
        self.assertContains(r, 'La caja está cerrada')

    def test_sin_correo_configurado_el_qr_se_cobra_como_siempre(self):
        CuentaCorreo.objects.update(activo=False)
        pedido = Pedido.objects.create(mesa=self.mesa)
        item = PedidoItem.objects.create(pedido=pedido, plato=self.lomo)
        self.client.post(reverse('cobrar', args=[pedido.pk]), {'metodo_pago': 'qr', 'items': [item.pk]})
        self.assertFalse(CobroQR.objects.exists())
        self.assertEqual(Pago.objects.get().metodo, 'qr')

    def test_cobro_de_otra_sucursal_no_se_ve(self):
        otra = Sucursal.objects.create(empresa=Empresa.objects.create(nombre='O', slug='o'), nombre='X', plan=Plan.objects.first())
        with tenant.en_sucursal(otra):
            ajeno = CobroQR.objects.create(monto=1, codigo='111', datos={'tipo': 'venta', 'lineas': [], 'cliente': '', 'cocina': False},
                                           creado_por=self.cajera)
        for nombre in ['qr_esperar', 'qr_estado']:
            self.assertEqual(self.client.get(reverse(nombre, args=[ajeno.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('qr_confirmar', args=[ajeno.pk])).status_code, 404)


class ConfigurarQRTests(Base):
    def test_solo_admin_y_clave_cifrada(self):
        self.usuario('Caja')
        self.assertEqual(self.client.get(reverse('qr_configurar')).status_code, 403)
        self.admin()
        r = self.client.post(reverse('qr_configurar'), {'activo': 'on', 'correo': 'x@gmail.com', 'remitentes': 'bnb.com.bo',
                                                       'clave': '', 'minutos_espera': 5, 'servidor': 'imap.gmail.com'})
        self.assertContains(r, 'completa el correo')
        self.client.post(reverse('qr_configurar'), {'activo': 'on', 'correo': 'x@gmail.com', 'remitentes': 'bnb.com.bo', 'exigir_firma': 'on',
                                                   'clave': 'abcd efgh ijkl mnop', 'minutos_espera': 5, 'servidor': 'imap.gmail.com'})
        cuenta = CuentaCorreo.objects.get()
        self.assertTrue(cuenta.configurada)
        self.assertEqual(cuenta.clave, 'abcdefghijklmnop')
        self.assertNotContains(self.client.get(reverse('qr_configurar')), 'abcdefghijklmnop')

    def test_probar_muestra_como_se_leen_los_correos(self):
        self.admin()
        CuentaCorreo.objects.create(sucursal=self.sucursal, correo='x@gmail.com', remitentes='bcp.com.bo')
        with mock.patch.object(pagos_qr, 'leer_correos', return_value=[aviso('77,00', glosa='123')]):
            r = self.client.post(reverse('qr_configurar'), {'correo': 'x@gmail.com', 'remitentes': 'bcp.com.bo', 'exigir_firma': 'on',
                                                           'minutos_espera': 5, 'servidor': 'imap.gmail.com', 'probar': '1'})
        self.assertContains(r, 'Conexión correcta')
        self.assertContains(r, '77,00')
        self.assertContains(r, 'JUAN PEREZ')
