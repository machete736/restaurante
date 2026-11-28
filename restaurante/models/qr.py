"""Pagos QR verificados leyendo el correo: cuenta de Gmail de cada sucursal, cobros en espera y correos leídos."""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from ..tenant import PorSucursal, sucursal_actual_id
from .validadores import validar_tamano


def _fernet():
    """Clave de cifrado: CIFRADO_CLAVE si existe; si no, derivada de SECRET_KEY (cambiarla obliga a reingresar las contraseñas)."""
    clave = getattr(settings, 'CIFRADO_CLAVE', '') or settings.SECRET_KEY
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(clave.encode()).digest()))


class CuentaCorreo(models.Model):
    """El Gmail de la sucursal donde llegan los avisos de pago del banco / Yape."""

    sucursal = models.OneToOneField('Sucursal', on_delete=models.CASCADE, related_name='cuenta_correo')
    activo = models.BooleanField('Verificar los pagos QR leyendo el correo', default=False)
    correo = models.EmailField('Correo (Gmail)', blank=True)
    clave_cifrada = models.TextField(blank=True, editable=False)
    servidor = models.CharField('Servidor IMAP', max_length=100, default='imap.gmail.com')
    remitentes = models.CharField(
        'Remitentes del banco', max_length=300, blank=True,
        help_text='Correos o dominios que mandan los avisos de pago, separados por coma (ej. notificaciones@bcp.com.bo, bnb.com.bo). '
                  'Solo se aceptan avisos de estos remitentes.')
    exigir_firma = models.BooleanField(
        'Exigir firma digital del banco (recomendado)', default=True,
        help_text='Gmail comprueba que el correo realmente lo mandó el banco (DKIM/DMARC). Sin esto, un correo falso podría confirmar un pago.')
    minutos_espera = models.PositiveSmallIntegerField('Minutos de espera', default=5, validators=[MinValueValidator(1), MaxValueValidator(30)])
    qr_imagen = models.ImageField('Imagen del QR para cobrar', upload_to='qr/', blank=True, validators=[validar_tamano])
    ultimo_chequeo = models.DateTimeField(null=True, blank=True, editable=False)
    ultimo_error = models.CharField(max_length=300, blank=True, editable=False)

    class Meta:
        app_label = 'restaurante'

    def __str__(self):
        return f'{self.correo or "sin correo"} ({self.sucursal})'

    def guardar_clave(self, clave):
        self.clave_cifrada = _fernet().encrypt(clave.replace(' ', '').encode()).decode() if clave else ''

    @property
    def clave(self):
        if not self.clave_cifrada:
            return ''
        try:
            return _fernet().decrypt(self.clave_cifrada.encode()).decode()
        except InvalidToken:
            return ''

    def lista_remitentes(self):
        return [r.strip().lower().lstrip('@') for r in self.remitentes.split(',') if r.strip()]

    @property
    def configurada(self):
        """¿Está todo para verificar solo?"""
        return self.activo and bool(self.correo and self.clave and self.lista_remitentes())


class CobroQR(models.Model):
    """Un cobro esperando que llegue el aviso del banco. Al confirmarse se crea el Pago como cualquier cobro."""

    class Estado(models.TextChoices):
        ESPERANDO = 'esperando', 'Esperando el pago'
        CONFIRMADO = 'confirmado', 'Confirmado'
        CANCELADO = 'cancelado', 'Cancelado'

    sucursal = models.ForeignKey('Sucursal', on_delete=models.PROTECT, default=sucursal_actual_id, editable=False, related_name='+')
    monto = models.DecimalField(max_digits=8, decimal_places=2)
    codigo = models.CharField('Código para la glosa', max_length=6)
    datos = models.JSONField(help_text='Qué se está cobrando (pedido y platos, o venta rápida).')
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.ESPERANDO)
    creado = models.DateTimeField(default=timezone.now)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    confirmado_en = models.DateTimeField(null=True, blank=True)
    automatico = models.BooleanField(default=False, help_text='Confirmado por el aviso del banco (no a mano).')
    confirmado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    pago = models.OneToOneField('Pago', on_delete=models.SET_NULL, null=True, blank=True, related_name='cobro_qr')

    objects = PorSucursal()

    class Meta:
        app_label = 'restaurante'
        ordering = ['-creado']

    def __str__(self):
        return f'QR {self.monto} ({self.get_estado_display()})'

    @property
    def vence(self):
        return self.creado + timezone.timedelta(minutes=self.sucursal.cuenta_correo.minutos_espera)


class CorreoLeido(models.Model):
    """Aviso de pago leído del correo (cada uno confirma como mucho un cobro)."""

    sucursal = models.ForeignKey('Sucursal', on_delete=models.CASCADE, default=sucursal_actual_id, editable=False, related_name='+')
    message_id = models.CharField(max_length=300)
    remitente = models.CharField(max_length=200)
    asunto = models.CharField(max_length=300, blank=True)
    recibido = models.DateTimeField()
    monto = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    pagador = models.CharField(max_length=150, blank=True)
    glosa = models.CharField(max_length=200, blank=True)
    firma_ok = models.BooleanField(default=False)
    texto = models.TextField(blank=True, help_text='Inicio del texto, para revisar avisos que no se pudieron leer.')
    cobro = models.OneToOneField(CobroQR, on_delete=models.SET_NULL, null=True, blank=True, related_name='correo')
    leido_en = models.DateTimeField(auto_now_add=True)

    objects = PorSucursal()

    class Meta:
        app_label = 'restaurante'
        ordering = ['-recibido']
        constraints = [models.UniqueConstraint(fields=['sucursal', 'message_id'], name='correo_una_vez_por_sucursal')]

    def __str__(self):
        return f'{self.remitente} {self.monto}'

    @property
    def reconocido(self):
        return self.monto is not None
