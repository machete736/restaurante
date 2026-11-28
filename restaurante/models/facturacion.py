"""Facturación en línea del SIN (SIAT), modalidad computarizada en línea, sector compra-venta.

- DatosFacturacion: NIT y códigos SIAT de la sucursal, token delegado (cifrado), CUIS y numeración.
- Cufd: código diario (24 h) con su código de control.
- Catalogo: paramétricas sincronizadas del SIN (actividades, productos, leyendas, documentos de identidad...).
- Factura: una por cobro facturado; guarda el XML enviado, el CUF y la respuesta del SIN.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone

from ..tenant import PorSucursal, sucursal_actual_id
from .qr import _fernet

PILOTO, PRODUCCION = 2, 1


class DatosFacturacion(models.Model):
    class Ambiente(models.IntegerChoices):
        PILOTO = PILOTO, 'Pruebas / piloto'
        PRODUCCION = PRODUCCION, 'Producción'

    sucursal = models.OneToOneField('Sucursal', on_delete=models.CASCADE, related_name='datos_facturacion')
    activo = models.BooleanField('Facturar en esta sucursal', default=False)
    practica = models.BooleanField('Modo práctica (no envía al SIN, sin validez fiscal)', default=True)
    ambiente = models.PositiveSmallIntegerField(choices=Ambiente.choices, default=PILOTO)
    nit = models.CharField('NIT del emisor', max_length=20, blank=True)
    razon_social = models.CharField('Razón social', max_length=200, blank=True)
    municipio = models.CharField(max_length=60, default='La Paz')
    telefono = models.CharField(max_length=30, blank=True)
    direccion = models.CharField(max_length=200, blank=True)
    codigo_sistema = models.CharField('Código de sistema (lo da el SIN)', max_length=50, blank=True)
    codigo_sucursal = models.PositiveIntegerField('Código de sucursal SIN', default=0, help_text='0 = casa matriz.')
    codigo_punto_venta = models.PositiveIntegerField('Código de punto de venta', default=0)
    actividad_economica = models.CharField('Actividad económica', max_length=20, blank=True, help_text='Ej. 561000 (restaurantes).')
    codigo_producto_sin = models.CharField('Código de producto SIN', max_length=20, blank=True,
                                           help_text='Código SIN para los platos (de la lista de productos de tu actividad).')
    unidad_medida = models.PositiveIntegerField('Unidad de medida SIN', default=58, help_text='Código de la paramétrica (58 = unidad de servicio).')
    token_cifrado = models.TextField(blank=True, editable=False)
    url_servicios = models.URLField('Servicios SIAT', default='https://pilotosiatservicios.impuestos.gob.bo/v2/')
    url_qr = models.URLField('Consulta QR', default='https://pilotosiat.impuestos.gob.bo/consulta/QR')
    cuis = models.CharField(max_length=50, blank=True, editable=False)
    cuis_vence = models.DateTimeField(null=True, blank=True, editable=False)
    ultimo_numero = models.PositiveIntegerField('Último número de factura', default=0)

    class Meta:
        app_label = 'restaurante'
        verbose_name_plural = 'datos de facturación'

    def __str__(self):
        return f'{self.razon_social or "Sin razón social"} ({self.nit})'

    def guardar_token(self, token):
        self.token_cifrado = _fernet().encrypt(token.strip().encode()).decode() if token else ''

    @property
    def token(self):
        if not self.token_cifrado:
            return ''
        try:
            return _fernet().decrypt(self.token_cifrado.encode()).decode()
        except Exception:  # clave de cifrado cambiada
            return ''

    @property
    def listo(self):
        """¿Puede emitir? En práctica basta NIT y razón social; en línea, además, token y código de sistema."""
        base = self.activo and self.nit and self.razon_social and self.actividad_economica and self.codigo_producto_sin
        return bool(base and (self.practica or (self.token and self.codigo_sistema)))


class Cufd(models.Model):
    sucursal = models.ForeignKey('Sucursal', on_delete=models.CASCADE, default=sucursal_actual_id, editable=False, related_name='+')
    codigo = models.CharField(max_length=100)
    codigo_control = models.CharField(max_length=50)
    direccion = models.CharField(max_length=200, blank=True)
    vence = models.DateTimeField()
    creado = models.DateTimeField(default=timezone.now)

    objects = PorSucursal()

    class Meta:
        app_label = 'restaurante'
        ordering = ['-creado']


class Catalogo(models.Model):
    """Paramétricas del SIN (por sucursal, porque dependen del NIT)."""

    class Tipo(models.TextChoices):
        ACTIVIDAD = 'actividad', 'Actividades económicas'
        PRODUCTO = 'producto', 'Productos y servicios'
        LEYENDA = 'leyenda', 'Leyendas de factura'
        UNIDAD = 'unidad', 'Unidades de medida'
        DOCUMENTO = 'documento', 'Tipos de documento de identidad'
        METODO = 'metodo', 'Métodos de pago'
        MOTIVO = 'motivo', 'Motivos de anulación'

    sucursal = models.ForeignKey('Sucursal', on_delete=models.CASCADE, default=sucursal_actual_id, editable=False, related_name='+')
    tipo = models.CharField(max_length=12, choices=Tipo.choices)
    codigo = models.CharField(max_length=30)
    descripcion = models.CharField(max_length=500)
    actividad = models.CharField(max_length=20, blank=True)

    objects = PorSucursal()

    class Meta:
        app_label = 'restaurante'
        ordering = ['tipo', 'codigo']
        indexes = [models.Index(fields=['sucursal', 'tipo'])]

    def __str__(self):
        return f'{self.codigo} - {self.descripcion}'


class EventoSignificativo(models.Model):
    """Contingencia: periodo sin conexión con el SIN. Sus facturas se emiten fuera de línea y se envían juntas en un paquete."""

    class Estado(models.TextChoices):
        ABIERTO = 'abierto', 'Sin conexión (acumulando facturas)'
        REGISTRADO = 'registrado', 'Evento registrado en el SIN'
        ENVIADO = 'enviado', 'Paquete enviado, esperando validación'
        CERRADO = 'cerrado', 'Validado'

    class Motivo(models.IntegerChoices):
        INTERNET = 1, 'Corte del servicio de internet'
        SIN = 2, 'Inaccesibilidad al servicio web del SIN'

    sucursal = models.ForeignKey('Sucursal', on_delete=models.CASCADE, default=sucursal_actual_id, editable=False, related_name='+')
    motivo = models.PositiveSmallIntegerField(choices=Motivo.choices, default=Motivo.INTERNET)
    inicio = models.DateTimeField()
    fin = models.DateTimeField(null=True, blank=True)
    cufd_evento = models.CharField(max_length=100)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.ABIERTO)
    codigo_evento = models.CharField(max_length=50, blank=True)
    codigo_recepcion = models.CharField('Recepción del paquete', max_length=100, blank=True)
    mensajes = models.TextField(blank=True)

    objects = PorSucursal()

    class Meta:
        app_label = 'restaurante'
        ordering = ['-inicio']

    def __str__(self):
        return f'Evento {self.get_motivo_display()} desde {self.inicio:%d/%m %H:%M}'


class Factura(models.Model):
    class Estado(models.TextChoices):
        PRACTICA = 'practica', 'Práctica (sin validez fiscal)'
        VALIDADA = 'validada', 'Validada por el SIN'
        PENDIENTE = 'pendiente', 'Fuera de línea (por enviar)'
        RECHAZADA = 'rechazada', 'Rechazada por el SIN'
        ANULADA = 'anulada', 'Anulada'

    class Documento(models.IntegerChoices):
        CI = 1, 'CI'
        CEX = 2, 'CEX'
        PAS = 3, 'Pasaporte'
        OD = 4, 'Otro documento'
        NIT = 5, 'NIT'

    sucursal = models.ForeignKey('Sucursal', on_delete=models.PROTECT, default=sucursal_actual_id, editable=False, related_name='+')
    pago = models.OneToOneField('Pago', on_delete=models.PROTECT, related_name='factura')
    numero = models.PositiveIntegerField()
    cuf = models.CharField(max_length=100)
    cufd = models.CharField(max_length=100, blank=True)
    fecha_emision = models.DateTimeField()
    razon_social = models.CharField('Razón social del cliente', max_length=200)
    tipo_documento = models.PositiveSmallIntegerField(choices=Documento.choices, default=Documento.CI)
    numero_documento = models.CharField(max_length=20)
    complemento = models.CharField(max_length=5, blank=True)
    metodo_pago = models.PositiveSmallIntegerField(default=1)
    monto = models.DecimalField(max_digits=10, decimal_places=2)
    leyenda = models.CharField(max_length=500, blank=True)
    estado = models.CharField(max_length=10, choices=Estado.choices)
    fuera_de_linea = models.BooleanField(default=False, help_text='Emitida en contingencia (tipo de emisión 2).')
    evento = models.ForeignKey(EventoSignificativo, on_delete=models.SET_NULL, null=True, blank=True, related_name='facturas')
    ambiente = models.PositiveSmallIntegerField(default=PILOTO)
    codigo_recepcion = models.CharField(max_length=100, blank=True)
    mensajes = models.TextField(blank=True, help_text='Respuesta / errores del SIN.')
    xml = models.TextField(blank=True)
    emitida_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    anulada_en = models.DateTimeField(null=True, blank=True)
    motivo_anulacion = models.CharField(max_length=200, blank=True)

    objects = PorSucursal()

    class Meta:
        app_label = 'restaurante'
        ordering = ['-numero']
        constraints = [models.UniqueConstraint(fields=['sucursal', 'numero'], name='factura_numero_unico')]

    def __str__(self):
        return f'Factura {self.numero}'
