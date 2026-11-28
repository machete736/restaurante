"""Configuración de cada sucursal: nombre, logo, moneda, colores, datos del recibo, modo de cocina."""
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from PIL import Image, ImageOps

from ..tenant import actual
from .validadores import validar_tamano

color_hex = RegexValidator(r'^#[0-9a-fA-F]{6}$', 'Color en formato #RRGGBB.')


def reducir_logo(archivo, lado=400):
    """Logo a PNG de máx. 400 px conservando la transparencia."""
    img = ImageOps.exif_transpose(Image.open(archivo)).convert('RGBA')
    img.thumbnail((lado, lado))
    buf = BytesIO()
    img.save(buf, 'PNG', optimize=True)
    return ContentFile(buf.getvalue(), name=f'{Path(archivo.name).stem}.png')


class Configuracion(models.Model):
    sucursal = models.OneToOneField('Sucursal', on_delete=models.CASCADE, related_name='configuracion')
    nombre = models.CharField('Nombre del restaurante', max_length=80, default='Mi Restaurante')
    logo = models.ImageField(upload_to='config/', blank=True, validators=[validar_tamano])
    moneda = models.CharField('Símbolo de moneda', max_length=6, default='Bs')
    color_principal = models.CharField('Color principal (botones, resaltados)', max_length=7, default='#e8590c', validators=[color_hex])
    color_lateral = models.CharField('Color del menú lateral', max_length=7, default='#16181d', validators=[color_hex])
    ciudad = models.CharField('Ciudad (para Google Maps)', max_length=80, default='Bolivia')
    direccion = models.CharField('Dirección (sale en el recibo)', max_length=150, blank=True)
    telefono = models.CharField('Teléfono (sale en el recibo)', max_length=30, blank=True)
    nit = models.CharField('NIT', max_length=30, blank=True)
    mensaje_recibo = models.CharField('Mensaje al pie del recibo', max_length=150, default='¡Gracias por su visita!')

    class ModoCocina(models.TextChoices):
        SISTEMA = 'sistema', 'Pantalla de cocina en el sistema'
        TICKET = 'ticket', 'Ticket impreso (copia para cocina y para el cliente)'
        AMBOS = 'ambos', 'Pantalla de cocina y además ticket impreso'

    modo_cocina = models.CharField(
        'Cómo le llegan los pedidos a cocina', max_length=10, choices=ModoCocina.choices, default=ModoCocina.SISTEMA,
    )
    codigo_pais = models.CharField('Código de país para WhatsApp', max_length=4, default='591')
    cocina_alerta = models.PositiveSmallIntegerField(
        'Cocina: minutos para alerta naranja', default=8, validators=[MinValueValidator(1), MaxValueValidator(120)],
    )
    cocina_demora = models.PositiveSmallIntegerField(
        'Cocina: minutos para alerta roja', default=15, validators=[MinValueValidator(1), MaxValueValidator(240)],
    )

    class Meta:
        app_label = 'restaurante'
        verbose_name = 'configuración'
        verbose_name_plural = 'configuración'

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        if self.logo and not self.logo._committed:
            self.logo = reducir_logo(self.logo)
        super().save(*args, **kwargs)

    @property
    def imprime_comanda(self):
        return self.modo_cocina in (self.ModoCocina.TICKET, self.ModoCocina.AMBOS)

    @property
    def usa_pantalla(self):
        return self.modo_cocina in (self.ModoCocina.SISTEMA, self.ModoCocina.AMBOS)

    @classmethod
    def actual(cls):
        """La de la sucursal activa (se crea al primer uso). Sin sucursal: valores por defecto, sin guardar."""
        s = actual()
        if s is None:
            return cls(nombre=settings.SAAS_NOMBRE)
        return cls.objects.get_or_create(sucursal=s, defaults={'nombre': s.empresa.nombre})[0]
