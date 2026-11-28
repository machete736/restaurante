"""Conexión con el SIN (SIAT): servicios SOAP, CUF, XML de la factura computarizada compra-venta y emisión.

Referencias: siatinfo.impuestos.gob.bo (Generación CUF, Recepción Factura, Solicitud de token).
Los nombres de operaciones y campos siguen los servicios v2; si el WSDL del piloto difiere, se ajusta aquí.
"""
import base64
import gzip
import hashlib
import random
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import timedelta
from decimal import Decimal
from xml.sax.saxutils import escape

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import Catalogo, Cufd, DatosFacturacion, Factura, MetodoPago

NS = 'https://siat.impuestos.gob.bo/'
SERVICIOS = {
    'codigos': 'FacturacionCodigos',
    'sincronizacion': 'FacturacionSincronizacion',
    'compraventa': 'ServicioFacturacionCompraVenta',
}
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
    """Error del SIN o de la conexión (el mensaje es para mostrar)."""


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
        cuerpo = e.read()[:2000]
        try:
            raiz = ET.fromstring(cuerpo)
            raise SiatError(f'El SIN respondió {e.code}: {texto(raiz, "faultstring") or mensajes(raiz)}') from e
        except ET.ParseError:
            raise SiatError(f'El SIN respondió {e.code} (¿token vencido o inválido?).') from e
    except (urllib.error.URLError, OSError) as e:
        raise SiatError(f'Sin conexión con el SIN: {getattr(e, "reason", e)}') from e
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
            ('actividadEconomica', datos.actividad_economica), ('codigoProductoSin', datos.codigo_producto_sin),
            ('codigoProducto', codigo), ('descripcion', descripcion[:500]), ('cantidad', f'{cantidad:.2f}'),
            ('unidadMedida', datos.unidad_medida), ('precioUnitario', f'{precio:.2f}'), ('montoDescuento', '0.00'),
            ('subTotal', f'{cantidad * precio:.2f}'), ('numeroSerie', None), ('numeroImei', None),
        ]) + '</detalle>'
        for codigo, descripcion, cantidad, precio in lineas
    )
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<facturaComputarizadaCompraVenta xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xsi:noNamespaceSchemaLocation="facturaComputarizadaCompraVenta.xsd">'
            '<cabecera>' + ''.join(_x(k, v) for k, v in cab) + '</cabecera>' + det + '</facturaComputarizadaCompraVenta>')


def url_qr(datos, factura, tamano=1):
    return f'{datos.url_qr}?nit={datos.nit}&cuf={factura.cuf}&numero={factura.numero}&t={tamano}'


# --- Emisión ------------------------------------------------------------------------------------

def lineas_de(pago):
    lineas = [(str(i.plato_id), i.plato.nombre + (' (para llevar)' if i.para_llevar else ''), Decimal(i.cantidad), i.precio_unitario)
              for i in pago.items.select_related('plato')]
    if pago.costo_envio:
        lineas.append(('ENVIO', 'Costo de envío (delivery)', Decimal(1), pago.costo_envio))
    return lineas


def leyenda_para(datos):
    opciones = list(Catalogo.objects.filter(tipo=Catalogo.Tipo.LEYENDA, actividad=datos.actividad_economica)
                    .values_list('descripcion', flat=True))
    return random.choice(opciones) if opciones else LEYENDA_PRACTICA


def emitir(pago, cliente, usuario):
    """Crea y envía la factura del pago. cliente = {razon_social, tipo_documento, numero_documento, complemento}.
    Devuelve la Factura (validada, práctica, pendiente si no hubo conexión o rechazada con los mensajes del SIN)."""
    datos = DatosFacturacion.objects.get(sucursal=pago.pedido.sucursal_id)
    cufd = None if datos.practica else cufd_vigente(datos)  # SiatError: no se pudo ni empezar (sin número usado)
    with transaction.atomic():
        d = DatosFacturacion.objects.select_for_update().get(pk=datos.pk)
        d.ultimo_numero += 1
        d.save(update_fields=['ultimo_numero'])
        fecha = timezone.localtime()
        control = cufd.codigo_control if cufd else '0'
        factura = Factura(
            pago=pago, numero=d.ultimo_numero, fecha_emision=fecha, cufd=cufd.codigo if cufd else 'PRACTICA',
            cuf=generar_cuf(d.nit, fecha, d.codigo_sucursal, d.ultimo_numero, d.codigo_punto_venta, control),
            razon_social=cliente['razon_social'] or 'S/N', tipo_documento=cliente['tipo_documento'],
            numero_documento=cliente['numero_documento'] or '0', complemento=cliente.get('complemento', ''),
            metodo_pago=METODO_SIN.get(pago.metodo, 1), monto=pago.monto, leyenda=leyenda_para(d),
            estado=Factura.Estado.PRACTICA if d.practica else Factura.Estado.PENDIENTE, ambiente=d.ambiente, emitida_por=usuario,
        )
        factura.xml = generar_xml(d, factura, lineas_de(pago), (usuario.username if usuario else 'sistema'))
        factura.save()
    if not d.practica:
        enviar(factura, d)
    return factura


def enviar(factura, datos=None):
    """Envía (o reenvía) una factura al SIN y guarda el resultado."""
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
        factura.estado, factura.mensajes = Factura.Estado.PENDIENTE, str(e)
    else:
        if texto(r, 'codigoEstado') == VALIDADA:
            factura.estado, factura.codigo_recepcion = Factura.Estado.VALIDADA, texto(r, 'codigoRecepcion')
        else:
            factura.estado = Factura.Estado.RECHAZADA
        factura.mensajes = mensajes(r)[:2000]
    factura.save(update_fields=['estado', 'codigo_recepcion', 'mensajes'])
    return factura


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
