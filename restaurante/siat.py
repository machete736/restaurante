"""Conexión con el SIN (SIAT): servicios SOAP, CUF, XML de la factura computarizada compra-venta y emisión.

Referencias: siatinfo.impuestos.gob.bo (Generación CUF, Recepción Factura, Solicitud de token).
Los nombres de operaciones y campos siguen los servicios v2; si el WSDL del piloto difiere, se ajusta aquí.
"""
import base64
import gzip
import hashlib
import io
import random
import tarfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import timedelta
from decimal import Decimal
from xml.sax.saxutils import escape

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import Catalogo, Cufd, DatosFacturacion, EventoSignificativo, Factura, MetodoPago

NS = 'https://siat.impuestos.gob.bo/'
SERVICIOS = {
    'codigos': 'FacturacionCodigos',
    'sincronizacion': 'FacturacionSincronizacion',
    'compraventa': 'ServicioFacturacionCompraVenta',
    'operaciones': 'FacturacionOperaciones',
}
EMISION_FUERA_DE_LINEA = 2
MODALIDAD = 2          # computarizada en línea
EMISION_ONLINE = 1
SECTOR_COMPRA_VENTA = 1
TIPO_FACTURA = 1       # con derecho a crédito fiscal
VALIDADA, ANULACION_CONFIRMADA = '908', '905'
# Métodos de pago (paramétrica "tipo método de pago"; confirmar con la sincronizada).
METODO_SIN = {MetodoPago.EFECTIVO: 1, MetodoPago.TARJETA: 2, MetodoPago.QR: 7}
LEYENDA_LEY = 'ESTA FACTURA CONTRIBUYE AL DESARROLLO DEL PAÍS, EL USO ILÍCITO SERÁ SANCIONADO PENALMENTE DE ACUERDO A LEY'
LEYENDA_LINEA = 'Este documento es la Representación Gráfica de un Documento Fiscal Digital emitido en una modalidad de facturación en línea'
LEYENDA_PRACTICA = 'Ley N° 453: Tienes derecho a recibir información sobre las características y contenidos de los servicios que utilices.'


class SiatError(Exception):
    """Error del SIN o de la conexión (el mensaje es para mostrar). conexion=True: no se llegó al SIN (contingencia)."""

    def __init__(self, mensaje, conexion=False, motivo=1):
        super().__init__(mensaje)
        self.conexion, self.motivo = conexion, motivo


# --- SOAP -------------------------------------------------------------------------------------

def _post(url, cuerpo, cabeceras, timeout=25):
    """Transporte HTTP (aparte para poder simularlo en los tests)."""
    req = urllib.request.Request(url, data=cuerpo.encode('utf-8'), headers=cabeceras, method='POST')
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _local(tag):
    return tag.rsplit('}', 1)[-1]


def hijo(el, nombre):
    """Primer descendiente con ese nombre (sin importar el namespace)."""
    return next((x for x in el.iter() if _local(x.tag) == nombre), None)


def texto(el, nombre, defecto=''):
    x = hijo(el, nombre)
    return (x.text or '').strip() if x is not None and x.text else defecto


def mensajes(el):
    return '; '.join(f'{texto(m, "codigo")} {texto(m, "descripcion")}'.strip()
                     for m in el.iter() if _local(m.tag) == 'mensajesList') or texto(el, 'codigoDescripcion')


def llamar(datos, servicio, operacion, solicitud=None, campos=None):
    """Llama a una operación SOAP y devuelve el elemento de respuesta."""
    params = ''.join(f'<{k}>{escape(str(v))}</{k}>' for k, v in (campos or {}).items())
    cuerpo_op = f'<{solicitud}>{params}</{solicitud}>' if solicitud else ''
    sobre = ('<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
             f'xmlns:siat="{NS}"><soapenv:Header/><soapenv:Body><siat:{operacion}>{cuerpo_op}</siat:{operacion}>'
             '</soapenv:Body></soapenv:Envelope>')
    url = datos.url_servicios.rstrip('/') + '/' + SERVICIOS[servicio]
    cabeceras = {'Content-Type': 'text/xml; charset=utf-8', 'SOAPAction': '', 'apikey': f'TokenApi {datos.token}'}
    try:
        crudo = _post(url, sobre, cabeceras)
    except urllib.error.HTTPError as e:
        if e.code >= 500:  # el servicio del SIN no está disponible
            raise SiatError(f'El servicio del SIN no responde ({e.code}).', conexion=True, motivo=2) from e
        cuerpo = e.read()[:2000]
        try:
            raiz = ET.fromstring(cuerpo)
            raise SiatError(f'El SIN respondió {e.code}: {texto(raiz, "faultstring") or mensajes(raiz)}') from e
        except ET.ParseError:
            raise SiatError(f'El SIN respondió {e.code} (¿token vencido o inválido?).') from e
    except (urllib.error.URLError, OSError) as e:
        raise SiatError(f'Sin conexión con el SIN: {getattr(e, "reason", e)}', conexion=True) from e
    try:
        raiz = ET.fromstring(crudo)
    except ET.ParseError as e:
        raise SiatError('Respuesta del SIN ilegible.') from e
    if (falla := hijo(raiz, 'Fault')) is not None:
        raise SiatError(f'El SIN rechazó la solicitud: {texto(falla, "faultstring")}')
    cuerpo = hijo(raiz, 'Body')
    return list(cuerpo)[0] if cuerpo is not None and len(cuerpo) else raiz


def base(datos, con_cuis=True):
    """Campos comunes en el orden del SIN (alfabético; las solicitudes hijas agregan los suyos al final)."""
    campos = {'codigoAmbiente': datos.ambiente, 'codigoModalidad': MODALIDAD, 'codigoPuntoVenta': datos.codigo_punto_venta,
              'codigoSistema': datos.codigo_sistema, 'codigoSucursal': datos.codigo_sucursal}
    if con_cuis:
        campos['cuis'] = datos.cuis
    campos['nit'] = datos.nit
    return campos


def verificar_comunicacion(datos):
    r = llamar(datos, 'codigos', 'verificarComunicacion')
    return texto(r, 'transaccion') == 'true', mensajes(r)


def obtener_cuis(datos):
    r = llamar(datos, 'codigos', 'cuis', 'SolicitudCuis', base(datos, con_cuis=False))
    codigo = texto(r, 'codigo')
    if not codigo:
        raise SiatError(f'No se obtuvo el CUIS: {mensajes(r)}')
    datos.cuis = codigo
    datos.cuis_vence = parse_datetime(texto(r, 'fechaVigencia')) or timezone.now() + timedelta(days=365)
    datos.save(update_fields=['cuis', 'cuis_vence'])
    return codigo


def cufd_vigente(datos):
    """CUFD del día (se pide uno nuevo si no hay o vence en menos de 10 minutos)."""
    actual = Cufd.objects.filter(vence__gt=timezone.now() + timedelta(minutes=10)).first()
    if actual:
        return actual
    if not datos.cuis or (datos.cuis_vence and datos.cuis_vence <= timezone.now()):
        obtener_cuis(datos)
    r = llamar(datos, 'codigos', 'cufd', 'SolicitudCufd', base(datos))
    codigo = texto(r, 'codigo')
    if not codigo:
        raise SiatError(f'No se obtuvo el CUFD: {mensajes(r)}')
    return Cufd.objects.create(codigo=codigo, codigo_control=texto(r, 'codigoControl'), direccion=texto(r, 'direccion'),
                               vence=parse_datetime(texto(r, 'fechaVigencia')) or timezone.now() + timedelta(hours=24))


SINCRONIZAR = [
    (Catalogo.Tipo.ACTIVIDAD, 'sincronizarActividades', 'codigoCaeb', 'descripcion', None),
    (Catalogo.Tipo.LEYENDA, 'sincronizarListaLeyendasFactura', 'codigoActividad', 'descripcionLeyenda', 'codigoActividad'),
    (Catalogo.Tipo.PRODUCTO, 'sincronizarListaProductosServicios', 'codigoProducto', 'descripcionProducto', 'codigoActividad'),
    (Catalogo.Tipo.UNIDAD, 'sincronizarParametricaUnidadMedida', 'codigoClasificador', 'descripcion', None),
    (Catalogo.Tipo.DOCUMENTO, 'sincronizarParametricaTipoDocumentoIdentidad', 'codigoClasificador', 'descripcion', None),
    (Catalogo.Tipo.METODO, 'sincronizarParametricaTipoMetodoPago', 'codigoClasificador', 'descripcion', None),
    (Catalogo.Tipo.MOTIVO, 'sincronizarParametricaMotivoAnulacion', 'codigoClasificador', 'descripcion', None),
]


def sincronizar(datos):
    """Descarga las paramétricas del SIN y reemplaza las guardadas. Devuelve {tipo: cantidad}."""
    if not datos.cuis:
        obtener_cuis(datos)
    resultado = {}
    for tipo, operacion, cod, desc, act in SINCRONIZAR:
        r = llamar(datos, 'sincronizacion', operacion, 'SolicitudSincronizacion', {
            'codigoAmbiente': datos.ambiente, 'codigoPuntoVenta': datos.codigo_punto_venta, 'codigoSistema': datos.codigo_sistema,
            'codigoSucursal': datos.codigo_sucursal, 'cuis': datos.cuis, 'nit': datos.nit})
        filas = []
        for el in r.iter():
            campos = {_local(c.tag): (c.text or '').strip() for c in el}
            if cod in campos and desc in campos:
                filas.append(Catalogo(tipo=tipo, codigo=campos[cod][:30], descripcion=campos[desc][:500],
                                      actividad=campos.get(act, '')[:20] if act else ''))
        with transaction.atomic():
            Catalogo.objects.filter(tipo=tipo).delete()
            Catalogo.objects.bulk_create(filas)
        resultado[tipo] = len(filas)
    return resultado


# --- CUF, XML, literal ------------------------------------------------------------------------

def mod11(cadena):
    """Dígito autoverificador módulo 11 (pesos 2..9 de derecha a izquierda)."""
    suma, mult = 0, 2
    for c in reversed(cadena):
        suma += int(c) * mult
        mult = 2 if mult == 9 else mult + 1
    digito = suma % 11
    return '1' if digito == 10 else str(digito)


def generar_cuf(nit, fecha, sucursal, numero, punto_venta, codigo_control, modalidad=MODALIDAD, emision=EMISION_ONLINE,
                tipo_factura=TIPO_FACTURA, sector=SECTOR_COMPRA_VENTA):
    cadena = (f'{int(nit):013d}{fecha:%Y%m%d%H%M%S}{fecha.microsecond // 1000:03d}{sucursal:04d}{modalidad}{emision}'
              f'{tipo_factura}{sector:02d}{numero:010d}{punto_venta:04d}')
    cadena += mod11(cadena)
    return format(int(cadena), 'X') + codigo_control


UNIDADES = ['', 'uno', 'dos', 'tres', 'cuatro', 'cinco', 'seis', 'siete', 'ocho', 'nueve', 'diez', 'once', 'doce', 'trece',
            'catorce', 'quince', 'dieciséis', 'diecisiete', 'dieciocho', 'diecinueve', 'veinte', 'veintiuno', 'veintidós',
            'veintitrés', 'veinticuatro', 'veinticinco', 'veintiséis', 'veintisiete', 'veintiocho', 'veintinueve']
DECENAS = ['', '', '', 'treinta', 'cuarenta', 'cincuenta', 'sesenta', 'setenta', 'ochenta', 'noventa']
CENTENAS = ['', 'ciento', 'doscientos', 'trescientos', 'cuatrocientos', 'quinientos', 'seiscientos', 'setecientos',
            'ochocientos', 'novecientos']


def _letras(n):
    if n == 0:
        return 'cero'
    if n < 30:
        return UNIDADES[n]
    if n < 100:
        return DECENAS[n // 10] + ('' if n % 10 == 0 else ' y ' + UNIDADES[n % 10])
    if n == 100:
        return 'cien'
    if n < 1000:
        return CENTENAS[n // 100] + ('' if n % 100 == 0 else ' ' + _letras(n % 100))
    if n < 1_000_000:
        miles = 'mil' if n // 1000 == 1 else _letras(n // 1000).replace('uno', 'un') + ' mil'
        return miles + ('' if n % 1000 == 0 else ' ' + _letras(n % 1000))
    millones = 'un millón' if n // 1_000_000 == 1 else _letras(n // 1_000_000).replace('uno', 'un') + ' millones'
    return millones + ('' if n % 1_000_000 == 0 else ' ' + _letras(n % 1_000_000))


def literal(monto):
    """45.50 -> 'Cuarenta y cinco 50/100 Bolivianos'."""
    entero = int(monto)
    centavos = int((Decimal(monto) - entero) * 100)
    texto_ = _letras(entero)
    return f'{texto_[0].upper()}{texto_[1:]} {centavos:02d}/100 Bolivianos'


def _x(nombre, valor):
    if valor is None or valor == '':
        return f'<{nombre} xsi:nil="true"/>'
    return f'<{nombre}>{escape(str(valor))}</{nombre}>'


def generar_xml(datos, factura, lineas, usuario):
    """XML de la factura computarizada compra-venta (orden de campos del XSD)."""
    m = f'{factura.monto:.2f}'
    cab = [
        ('nitEmisor', datos.nit), ('razonSocialEmisor', datos.razon_social), ('municipio', datos.municipio),
        ('telefono', datos.telefono), ('numeroFactura', factura.numero), ('cuf', factura.cuf), ('cufd', factura.cufd),
        ('codigoSucursal', datos.codigo_sucursal), ('direccion', datos.direccion), ('codigoPuntoVenta', datos.codigo_punto_venta),
        ('fechaEmision', timezone.localtime(factura.fecha_emision).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3]),
        ('nombreRazonSocial', factura.razon_social), ('codigoTipoDocumentoIdentidad', factura.tipo_documento),
        ('numeroDocumento', factura.numero_documento), ('complemento', factura.complemento), ('codigoCliente', factura.numero_documento),
        ('codigoMetodoPago', factura.metodo_pago), ('numeroTarjeta', None), ('montoTotal', m), ('montoTotalSujetoIva', m),
        ('codigoMoneda', 1), ('tipoCambio', 1), ('montoTotalMoneda', m), ('montoGiftCard', None), ('descuentoAdicional', '0.00'),
        ('codigoExcepcion', 0), ('cafc', None), ('leyenda', factura.leyenda), ('usuario', usuario[:100]),
        ('codigoDocumentoSector', SECTOR_COMPRA_VENTA),
    ]
    det = ''.join(
        '<detalle>' + ''.join(_x(k, v) for k, v in [
            ('actividadEconomica', datos.actividad_economica), ('codigoProductoSin', producto_sin or datos.codigo_producto_sin),
            ('codigoProducto', codigo), ('descripcion', descripcion[:500]), ('cantidad', f'{cantidad:.2f}'),
            ('unidadMedida', datos.unidad_medida), ('precioUnitario', f'{precio:.2f}'), ('montoDescuento', '0.00'),
            ('subTotal', f'{cantidad * precio:.2f}'), ('numeroSerie', None), ('numeroImei', None),
        ]) + '</detalle>'
        for codigo, descripcion, cantidad, precio, producto_sin in lineas
    )
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<facturaComputarizadaCompraVenta xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xsi:noNamespaceSchemaLocation="facturaComputarizadaCompraVenta.xsd">'
            '<cabecera>' + ''.join(_x(k, v) for k, v in cab) + '</cabecera>' + det + '</facturaComputarizadaCompraVenta>')


def url_qr(datos, factura, tamano=1):
    return f'{datos.url_qr}?nit={datos.nit}&cuf={factura.cuf}&numero={factura.numero}&t={tamano}'


# --- Emisión ------------------------------------------------------------------------------------

def lineas_de(pago, producto_general=''):
    """(código, descripción, cantidad, precio, código de producto SIN) de cada línea del cobro."""
    lineas = [(str(i.plato_id), i.plato.nombre + (' (para llevar)' if i.para_llevar else ''), Decimal(i.cantidad), i.precio_unitario,
               i.plato.codigo_producto_sin or producto_general)
              for i in pago.items.select_related('plato')]
    if pago.costo_envio:
        lineas.append(('ENVIO', 'Costo de envío (delivery)', Decimal(1), pago.costo_envio, producto_general))
    return lineas


def leyenda_para(datos):
    opciones = list(Catalogo.objects.filter(tipo=Catalogo.Tipo.LEYENDA, actividad=datos.actividad_economica)
                    .values_list('descripcion', flat=True))
    return random.choice(opciones) if opciones else LEYENDA_PRACTICA


def emitir(pago, cliente, usuario):
    """Crea y envía la factura del pago. cliente = {razon_social, tipo_documento, numero_documento, complemento}.
    Sin conexión con el SIN se emite fuera de línea (contingencia) con el último CUFD y se envía después en paquete."""
    datos = DatosFacturacion.objects.get(sucursal=pago.pedido.sucursal_id)
    cufd, fuera_de_linea, motivo = None, False, 1
    if not datos.practica:
        try:
            cufd = cufd_vigente(datos)
        except SiatError as e:
            cufd = Cufd.objects.first() if e.conexion else None
            if cufd is None:  # no se pudo ni empezar: no se gasta un número
                raise SiatError(f'{e} Aún no hay un CUFD guardado para facturar sin conexión.' if e.conexion else str(e)) from e
            fuera_de_linea, motivo = True, e.motivo
    with transaction.atomic():
        d = DatosFacturacion.objects.select_for_update().get(pk=datos.pk)
        d.ultimo_numero += 1
        d.save(update_fields=['ultimo_numero'])
        factura = Factura(
            pago=pago, numero=d.ultimo_numero, fecha_emision=timezone.localtime(), cufd=cufd.codigo if cufd else 'PRACTICA',
            razon_social=cliente['razon_social'] or 'S/N', tipo_documento=cliente['tipo_documento'],
            numero_documento=cliente['numero_documento'] or '0', complemento=cliente.get('complemento', ''),
            metodo_pago=METODO_SIN.get(pago.metodo, 1), monto=pago.monto, leyenda=leyenda_para(d),
            estado=Factura.Estado.PRACTICA if d.practica else Factura.Estado.PENDIENTE, ambiente=d.ambiente, emitida_por=usuario,
        )
        armar(factura, d, cufd.codigo_control if cufd else '0', fuera_de_linea)
        factura.save()
    if fuera_de_linea:
        a_contingencia(factura, d, motivo)
    elif not d.practica:
        enviar(factura, d)
    return factura


def armar(factura, datos, codigo_control, fuera_de_linea):
    """CUF (con el tipo de emisión) y XML de la factura."""
    factura.fuera_de_linea = fuera_de_linea
    factura.cuf = generar_cuf(datos.nit, timezone.localtime(factura.fecha_emision), datos.codigo_sucursal, factura.numero,
                              datos.codigo_punto_venta, codigo_control,
                              emision=EMISION_FUERA_DE_LINEA if fuera_de_linea else EMISION_ONLINE)
    usuario = factura.emitida_por.username if factura.emitida_por_id else 'sistema'
    factura.xml = generar_xml(datos, factura, lineas_de(factura.pago, datos.codigo_producto_sin), usuario)


def a_contingencia(factura, datos, motivo=1):
    """La factura queda fuera de línea dentro del evento significativo abierto (se crea si no hay)."""
    evento = EventoSignificativo.objects.filter(estado=EventoSignificativo.Estado.ABIERTO, cufd_evento=factura.cufd).first()
    if evento is None:
        evento = EventoSignificativo.objects.create(motivo=motivo, inicio=factura.fecha_emision, cufd_evento=factura.cufd)
    factura.evento, factura.estado = evento, Factura.Estado.PENDIENTE
    factura.mensajes = 'Emitida sin conexión con el SIN: se enviará en paquete al volver la conexión.'
    factura.save(update_fields=['evento', 'estado', 'mensajes', 'fuera_de_linea', 'cuf', 'xml'])


def enviar(factura, datos=None):
    """Envía una factura en línea al SIN. Si no hay conexión, pasa a contingencia (CUF fuera de línea)."""
    datos = datos or DatosFacturacion.objects.get(sucursal=factura.sucursal_id)
    comprimido = gzip.compress(factura.xml.encode('utf-8'))
    campos = {
        'codigoAmbiente': datos.ambiente, 'codigoDocumentoSector': SECTOR_COMPRA_VENTA, 'codigoEmision': EMISION_ONLINE,
        'codigoModalidad': MODALIDAD, 'codigoPuntoVenta': datos.codigo_punto_venta, 'codigoSistema': datos.codigo_sistema,
        'codigoSucursal': datos.codigo_sucursal, 'cufd': factura.cufd, 'cuis': datos.cuis, 'nit': datos.nit,
        'tipoFacturaDocumento': TIPO_FACTURA, 'archivo': base64.b64encode(comprimido).decode(),
        'fechaEnvio': timezone.localtime().strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3], 'hashArchivo': hashlib.sha256(comprimido).hexdigest(),
    }
    try:
        r = llamar(datos, 'compraventa', 'recepcionFactura', 'SolicitudServicioRecepcionFactura', campos)
    except SiatError as e:
        if e.conexion:
            control = Cufd.objects.filter(codigo=factura.cufd).values_list('codigo_control', flat=True).first() or ''
            armar(factura, datos, control, fuera_de_linea=True)
            a_contingencia(factura, datos, e.motivo)
            return factura
        factura.estado, factura.mensajes = Factura.Estado.RECHAZADA, str(e)
    else:
        if texto(r, 'codigoEstado') == VALIDADA:
            factura.estado, factura.codigo_recepcion = Factura.Estado.VALIDADA, texto(r, 'codigoRecepcion')
        else:
            factura.estado = Factura.Estado.RECHAZADA
        factura.mensajes = mensajes(r)[:2000]
    factura.save(update_fields=['estado', 'codigo_recepcion', 'mensajes'])
    return factura


def _paquete(facturas):
    """tar.gz con el XML de cada factura (en orden de número)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as tar:
        for f in facturas:
            contenido = f.xml.encode('utf-8')
            info = tarfile.TarInfo(f'factura_{f.numero}.xml')
            info.size = len(contenido)
            tar.addfile(info, io.BytesIO(contenido))
    return buf.getvalue()


def enviar_contingencia(datos):
    """Al volver la conexión: registra cada evento significativo, envía sus facturas en un paquete y lo valida.
    Devuelve un resumen. SiatError si sigue sin conexión o el SIN rechaza un paso (se puede reintentar)."""
    cufd = cufd_vigente(datos)
    ahora = timezone.localtime()
    hecho = []
    for ev in EventoSignificativo.objects.exclude(estado=EventoSignificativo.Estado.CERRADO).order_by('inicio'):
        facturas = list(ev.facturas.filter(estado=Factura.Estado.PENDIENTE).order_by('numero'))
        if not facturas:
            ev.estado = EventoSignificativo.Estado.CERRADO
            ev.save(update_fields=['estado'])
            continue
        comunes = {'codigoAmbiente': datos.ambiente, 'codigoDocumentoSector': SECTOR_COMPRA_VENTA, 'codigoEmision': EMISION_FUERA_DE_LINEA,
                   'codigoModalidad': MODALIDAD, 'codigoPuntoVenta': datos.codigo_punto_venta, 'codigoSistema': datos.codigo_sistema,
                   'codigoSucursal': datos.codigo_sucursal, 'cufd': cufd.codigo, 'cuis': datos.cuis, 'nit': datos.nit,
                   'tipoFacturaDocumento': TIPO_FACTURA}
        if ev.estado == EventoSignificativo.Estado.ABIERTO:
            ev.fin = ahora
            r = llamar(datos, 'operaciones', 'registroEventoSignificativo', 'SolicitudEventoSignificativo', {
                'codigoAmbiente': datos.ambiente, 'codigoMotivoEvento': ev.motivo, 'codigoPuntoVenta': datos.codigo_punto_venta,
                'codigoSistema': datos.codigo_sistema, 'codigoSucursal': datos.codigo_sucursal, 'cufd': cufd.codigo,
                'cufdEvento': ev.cufd_evento, 'cuis': datos.cuis, 'descripcion': ev.get_motivo_display(),
                'fechaHoraFinEvento': ahora.strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3],
                'fechaHoraInicioEvento': timezone.localtime(ev.inicio).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3], 'nit': datos.nit})
            if not (codigo := texto(r, 'codigoRecepcionEventoSignificativo')):
                ev.mensajes = mensajes(r)[:2000]
                ev.save(update_fields=['fin', 'mensajes'])
                raise SiatError(f'El SIN no registró el evento significativo: {ev.mensajes}')
            ev.codigo_evento, ev.estado = codigo, EventoSignificativo.Estado.REGISTRADO
            ev.save(update_fields=['fin', 'codigo_evento', 'estado'])
        if ev.estado == EventoSignificativo.Estado.REGISTRADO:
            paquete = _paquete(facturas)
            r = llamar(datos, 'compraventa', 'recepcionPaqueteFactura', 'SolicitudServicioRecepcionPaquete', {
                **comunes, 'archivo': base64.b64encode(paquete).decode(), 'fechaEnvio': ahora.strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3],
                'hashArchivo': hashlib.sha256(paquete).hexdigest(), 'cantidadFacturas': len(facturas), 'codigoEvento': ev.codigo_evento})
            if not (recepcion := texto(r, 'codigoRecepcion')):
                ev.mensajes = mensajes(r)[:2000]
                ev.save(update_fields=['mensajes'])
                raise SiatError(f'El SIN no recibió el paquete: {ev.mensajes}')
            ev.codigo_recepcion, ev.estado = recepcion, EventoSignificativo.Estado.ENVIADO
            ev.save(update_fields=['codigo_recepcion', 'estado'])
        r = llamar(datos, 'compraventa', 'validacionRecepcionPaqueteFactura', 'SolicitudServicioValidacionRecepcionPaquete',
                   {**comunes, 'codigoRecepcion': ev.codigo_recepcion})
        estado = texto(r, 'codigoEstado')
        if estado == '901':  # aún en proceso
            hecho.append(f'{len(facturas)} factura(s) enviadas; el SIN aún las está validando (vuelve a intentar en unos minutos).')
            continue
        # Observaciones por archivo (numeroArchivo = posición en el paquete).
        observadas = {}
        for m in r.iter():
            if _local(m.tag) == 'mensajesList' and texto(m, 'numeroArchivo').isdigit():
                observadas.setdefault(int(texto(m, 'numeroArchivo')), []).append(f'{texto(m, "codigo")} {texto(m, "descripcion")}')
        if estado not in (VALIDADA, '904'):  # rechazado entero
            ev.mensajes = mensajes(r)[:2000]
            ev.save(update_fields=['mensajes'])
            raise SiatError(f'El SIN rechazó el paquete: {ev.mensajes}')
        for i, f in enumerate(facturas):
            if i in observadas:
                f.estado, f.mensajes = Factura.Estado.RECHAZADA, '; '.join(observadas[i])[:2000]
            else:
                f.estado, f.codigo_recepcion, f.mensajes = Factura.Estado.VALIDADA, ev.codigo_recepcion, ''
            f.save(update_fields=['estado', 'codigo_recepcion', 'mensajes'])
        ev.estado = EventoSignificativo.Estado.CERRADO
        ev.save(update_fields=['estado'])
        hecho.append(f'{len(facturas) - len(observadas)} validada(s)' + (f', {len(observadas)} observada(s)' if observadas else ''))
    return ' · '.join(hecho) or 'No había facturas fuera de línea.'


def anular(factura, motivo, descripcion=''):
    """Anula en el SIN (o localmente si es de práctica)."""
    if factura.estado == Factura.Estado.ANULADA:
        return factura
    if factura.estado == Factura.Estado.VALIDADA:
        datos = DatosFacturacion.objects.get(sucursal=factura.sucursal_id)
        campos = {
            'codigoAmbiente': datos.ambiente, 'codigoDocumentoSector': SECTOR_COMPRA_VENTA, 'codigoEmision': EMISION_ONLINE,
            'codigoModalidad': MODALIDAD, 'codigoPuntoVenta': datos.codigo_punto_venta, 'codigoSistema': datos.codigo_sistema,
            'codigoSucursal': datos.codigo_sucursal, 'cufd': cufd_vigente(datos).codigo, 'cuis': datos.cuis, 'nit': datos.nit,
            'tipoFacturaDocumento': TIPO_FACTURA, 'codigoMotivo': motivo, 'cuf': factura.cuf,
        }
        r = llamar(datos, 'compraventa', 'anulacionFactura', 'SolicitudServicioAnulacionFactura', campos)
        if texto(r, 'codigoEstado') != ANULACION_CONFIRMADA:
            raise SiatError(f'El SIN no confirmó la anulación: {mensajes(r)}')
    factura.estado, factura.anulada_en = Factura.Estado.ANULADA, timezone.now()
    factura.motivo_anulacion = descripcion[:200]
    factura.save(update_fields=['estado', 'anulada_en', 'motivo_anulacion'])
    return factura
