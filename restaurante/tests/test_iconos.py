"""Íconos de cada sucursal (PC, celular, tableta) sacados de su logo."""
import shutil
import tempfile
from io import BytesIO

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from .. import tenant
from ..models import Configuracion, Sucursal
from .base import Base

MEDIA = tempfile.mkdtemp()


def png(ancho, alto, color=(200, 0, 0, 255)):
    buf = BytesIO()
    Image.new('RGBA', (ancho, alto), color).save(buf, 'PNG')
    return buf.getvalue()


def abrir(r):
    return Image.open(BytesIO(r.content))


@override_settings(MEDIA_ROOT=MEDIA)
class IconosTests(Base):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.conf = Configuracion.actual()
        self.conf.nombre = 'Pollos Doña Rosa del Valle'
        self.conf.logo = SimpleUploadedFile('logo.png', png(300, 100), content_type='image/png')
        self.conf.save()
        self.url = f'/pwa/{self.sucursal.pk}/'

    def test_todos_los_tamanos(self):
        for nombre, lado in [('favicon-16x16.png', 16), ('favicon-32x32.png', 32), ('apple-touch-icon.png', 180),
                             ('icon-192.png', 192), ('icon-512.png', 512), ('icon-maskable-512.png', 512)]:
            r = self.client.get(self.url + nombre)
            self.assertEqual(r.status_code, 200, nombre)
            self.assertEqual(abrir(r).size, (lado, lado), nombre)
        self.assertEqual(abrir(self.client.get(self.url + 'favicon.ico')).format, 'ICO')
        self.assertEqual(self.client.get(self.url + 'otro.png').status_code, 404)

    def test_logo_centrado_transparente_y_fondo_blanco_en_iphone(self):
        img = abrir(self.client.get(self.url + 'icon-512.png')).convert('RGBA')
        self.assertEqual(img.getpixel((256, 256)), (200, 0, 0, 255))
        self.assertEqual(img.getpixel((256, 10))[3], 0)
        self.assertEqual(img.getchannel('A').getbbox(), (0, 170, 512, 341))  # 3:1 sin deformar
        iphone = abrir(self.client.get(self.url + 'apple-touch-icon.png')).convert('RGBA')
        self.assertEqual(iphone.getpixel((1, 1)), (255, 255, 255, 255))

    def test_sin_logo_plato_con_el_color_de_la_sucursal(self):
        otra = Sucursal.objects.create(empresa=self.empresa, nombre='Otra', plan=self.sucursal.plan)
        with tenant.en_sucursal(otra):
            conf = Configuracion.actual()
        conf.color_principal = '#2b8a3e'
        conf.save()
        img = abrir(self.client.get(f'/pwa/{otra.pk}/icon-512.png')).convert('RGBA')
        self.assertEqual(img.getpixel((256, 30)), (0x2b, 0x8a, 0x3e, 255))  # borde del círculo, color principal
        self.assertEqual(img.getpixel((256, 256))[:3], (255, 255, 255))     # el plato
        self.assertEqual(img.getpixel((2, 2))[3], 0)
        self.assertEqual(self.client.get('/pwa/icon-192.png').status_code, 200)  # genérico, sin sucursal
        self.assertEqual(self.client.get('/pwa/999999/icon-192.png').status_code, 200)

    def test_logo_danado_usa_el_plato(self):
        self.conf.logo.name = 'config/no-existe.png'
        Configuracion.objects.filter(pk=self.conf.pk).update(logo='config/no-existe.png')
        self.assertEqual(self.client.get(self.url + 'icon-192.png').status_code, 200)

    def test_manifiesto_con_nombre_color_e_iconos(self):
        datos = self.client.get(self.url + 'manifest.json').json()
        self.assertEqual(datos['name'], 'Pollos Doña Rosa del Valle')
        self.assertLessEqual(len(datos['short_name']), 15)
        self.assertEqual(datos['start_url'], '/resto/')
        self.assertEqual(datos['theme_color'], self.conf.color_lateral)
        self.assertTrue(all(i['src'].startswith(self.url) for i in datos['icons']))
        self.assertEqual(self.client.get('/pwa/999999/manifest.json').status_code, 404)
        self.assertEqual(self.client.get('/pwa/manifest.json').status_code, 200)

    def test_paginas_usan_los_iconos_de_la_sucursal(self):
        self.assertContains(self.client.get('/resto/'), f'{self.url}apple-touch-icon.png?v=')
        self.admin()
        r = self.client.get('/configuracion/')
        self.assertContains(r, f'{self.url}manifest.json?v=')
        self.assertContains(r, f'{self.url}icon-512.png?v=')  # vista previa

    def test_nuevo_logo_cambia_la_version(self):
        antes = self.client.get('/resto/').content.decode()
        self.conf.logo = SimpleUploadedFile('otro.png', png(50, 50, (0, 0, 255, 255)), content_type='image/png')
        self.conf.save()
        self.assertNotEqual(antes, self.client.get('/resto/').content.decode())
        self.assertEqual(abrir(self.client.get(self.url + 'icon-192.png')).convert('RGBA').getpixel((96, 96)),
                         (0, 0, 255, 255))
