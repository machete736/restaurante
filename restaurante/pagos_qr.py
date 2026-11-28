"""Verificación de pagos QR leyendo los avisos del banco en el Gmail de la sucursal (IMAP).

Seguridad: solo se aceptan correos de los remitentes configurados, con firma DKIM/DMARC válida según Gmail
(cabecera Authentication-Results que agrega mx.google.com), recibidos después de crear el cobro, y cada
correo (Message-ID) confirma un solo cobro.
"""
import email
import html
import imaplib
import re
from datetime import timedelta, timezone as dt_timezone
from decimal import Decimal, InvalidOperation
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import CobroQR, CorreoLeido

INTERVALO = timedelta(seconds=5)     # como mucho una lectura del correo cada 5 s por sucursal
VENTANA_COBRO = timedelta(minutes=30)  # cobros más viejos ya no se emparejan solos
TOLERANCIA_RELOJ = timedelta(minutes=2)

# --- Lectura del texto de un aviso ---------------------------------------------------

MONTO = [
    re.compile(r'(?:Bs\.?|BOB)\s*:?\s*(\d[\d.,]*)', re.I),
    re.compile(r'(?:monto|importe|total)[^\d\n]{0,25}(\d[\d.,]*)', re.I),
    re.compile(r'(\d[\d.,]*)\s*(?:Bs\.?|BOB)\b', re.I),
]
PAGADOR = [
    re.compile(r'(?:originante|ordenante|remitente|pagador|enviado por|de parte de|nombre del cliente)\s*:?\s*([^\n\r:]{3,80})', re.I),
    re.compile(r'(?:recibiste|has recibido|te envi[oó]|te yape[oó])[^\n]{0,40}?\bde\s+([A-ZÁÉÍÓÚÑ][^\n\r,.:]{2,60})', re.I),
]
GLOSA = re.compile(r'(?:glosa|concepto|descripci[oó]n|mensaje|referencia|detalle)\s*:?\s*([^\n\r]{1,120})', re.I)
ES_PAGO = re.compile(r'recib|abono|acredit|transferencia|pago|yape|qr', re.I)


def a_decimal(texto):
    """'1.234,50' / '1,234.50' / '50,00' / '50' -> Decimal."""
    s = texto.strip().rstrip('.,')
    if ',' in s and '.' in s:
        s = s.replace('.', '').replace(',', '.') if s.rfind(',') > s.rfind('.') else s.replace(',', '')
    elif ',' in s:
        s = s.replace(',', '.') if len(s.rsplit(',', 1)[1]) <= 2 else s.replace(',', '')
    elif s.count('.') > 1 or (s.count('.') == 1 and len(s.rsplit('.', 1)[1]) == 3):
        s = s.replace('.', '')
    try:
        return Decimal(s).quantize(Decimal('0.01'))
    except InvalidOperation:
        return None


def texto_de(msg):
    """Texto plano del correo (si solo trae HTML, se le quitan las etiquetas)."""
    partes_html = []
    for parte in msg.walk():
        if parte.get_content_maintype() != 'text' or parte.get_filename():
            continue
        try:
            contenido = parte.get_payload(decode=True).decode(parte.get_content_charset() or 'utf-8', errors='replace')
        except (AttributeError, LookupError):
            continue
        if parte.get_content_subtype() == 'plain':
            return contenido
        partes_html.append(contenido)
    crudo = ' '.join(partes_html)
    crudo = re.sub(r'(?is)<(script|style).*?</\1>', ' ', crudo)
    crudo = re.sub(r'(?i)<br\s*/?>|</(p|div|tr|li|h\d)>', '\n', crudo)
    crudo = html.unescape(re.sub(r'<[^>]+>', ' ', crudo))
    return re.sub(r'[ \t\xa0]+', ' ', crudo)


def encabezado(msg, nombre):
    valor = msg.get(nombre, '')
    try:
        return str(make_header(decode_header(valor)))
    except (UnicodeDecodeError, LookupError):
        return valor


def firma_valida(msg, dominio):
    """Gmail agrega arriba 'Authentication-Results: mx.google.com; dkim=pass header.i=@banco...; dmarc=pass ...'.
    Solo se mira el que agregó Google (el remitente podría inventar otros más abajo)."""
    for ar in msg.get_all('Authentication-Results', []) or []:
        if not ar.strip().lower().startswith('mx.google.com'):
            continue
        ar = ar.lower()
        if re.search(r'dmarc=pass', ar) and re.search(r'header\.from=' + re.escape(dominio), ar):
            return True
        for d in re.findall(r'dkim=pass[^;]*?header\.[id]=@?([\w.-]+)', ar):
            if d == dominio or dominio.endswith('.' + d) or d.endswith('.' + dominio):
                return True
        return False
    return False


def remitente_permitido(direccion, permitidos):
    direccion = direccion.lower()
    return any(direccion == p or direccion.endswith('@' + p) or direccion.endswith('.' + p) for p in permitidos)


def analizar(msg):
    """Un correo -> datos del aviso (monto None si no se pudo leer como pago)."""
    remitente = parseaddr(msg.get('From', ''))[1].lower()
    asunto = encabezado(msg, 'Subject')
    texto = texto_de(msg)
    completo = f'{asunto}\n{texto}'
    try:
        fecha = parsedate_to_datetime(msg.get('Date'))
        if timezone.is_naive(fecha):
            fecha = fecha.replace(tzinfo=dt_timezone.utc)
    except (TypeError, ValueError, IndexError):
        fecha = None
    monto = None
    if ES_PAGO.search(completo):
        for patron in MONTO:
            m = patron.search(completo)
            if m and (monto := a_decimal(m.group(1))) and monto > 0:
                break
            monto = None
    pagador = next((m.group(1).strip() for p in PAGADOR if (m := p.search(texto))), '')
    m = GLOSA.search(texto)
    glosa = m.group(1).strip() if m else ''
    return {
        'message_id': (msg.get('Message-ID') or '').strip()[:300] or f'sin-id:{remitente}:{msg.get("Date")}',
        'remitente': remitente, 'asunto': asunto[:300], 'fecha': fecha, 'monto': monto,
        'pagador': pagador[:150], 'glosa': glosa[:200], 'texto': texto.strip()[:1500],
    }


# --- Conexión al correo -----------------------------------------------------------------

def leer_correos(cuenta, desde, remitentes=None, maximo=30):
    """Correos recibidos desde `desde` (de esos remitentes, si se indican). No los marca como leídos."""
    with imaplib.IMAP4_SSL(cuenta.servidor, timeout=12) as imap:
        imap.login(cuenta.correo, cuenta.clave)
        imap.select('INBOX', readonly=True)
        dia = desde.strftime('%d-%b-%Y')
        ids = set()
        for r in (remitentes or [None]):
            criterio = ['SINCE', dia] + (['FROM', f'"{r}"'] if r else [])
            _, datos = imap.search(None, *criterio)
            ids.update(datos[0].split())
        mensajes = []
        for i in sorted(ids, key=int)[-maximo:]:
            _, datos = imap.fetch(i, '(BODY.PEEK[])')
            if datos and isinstance(datos[0], tuple):
                mensajes.append(email.message_from_bytes(datos[0][1]))
        return mensajes


def probar(cuenta, maximo=15):
    """Para la pantalla de configuración: últimos correos (de cualquier remitente) y cómo se leen."""
    mensajes = leer_correos(cuenta, timezone.now() - timedelta(days=3), maximo=maximo)
    permitidos = cuenta.lista_remitentes()
    filas = []
    for msg in reversed(mensajes):
        d = analizar(msg)
        dominio = d['remitente'].rsplit('@', 1)[-1]
        d['permitido'] = remitente_permitido(d['remitente'], permitidos)
        d['firma_ok'] = firma_valida(msg, dominio)
        filas.append(d)
    return filas


# --- Emparejar avisos con cobros -----------------------------------------------------------

def revisar(sucursal):
    """Lee los avisos nuevos de la sucursal y confirma los cobros que coincidan. Devuelve los cobros confirmados.
    Se llama desde la pantalla de espera (cada pocos segundos), sin procesos en segundo plano."""
    cuenta = getattr(sucursal, 'cuenta_correo', None)
    if not cuenta or not cuenta.configurada:
        return []
    ahora = timezone.now()
    # Una lectura cada INTERVALO por sucursal, aunque haya varias pantallas esperando.
    with transaction.atomic():
        c = type(cuenta).objects.select_for_update().get(pk=cuenta.pk)
        if c.ultimo_chequeo and ahora - c.ultimo_chequeo < INTERVALO:
            return []
        c.ultimo_chequeo = ahora
        c.save(update_fields=['ultimo_chequeo'])
    esperando = list(CobroQR.objects.filter(estado=CobroQR.Estado.ESPERANDO, creado__gte=ahora - VENTANA_COBRO))
    if not esperando:
        return []
    desde = min(x.creado for x in esperando) - TOLERANCIA_RELOJ
    permitidos = cuenta.lista_remitentes()
    try:
        mensajes = leer_correos(cuenta, desde, remitentes=permitidos)
        error = ''
    except (imaplib.IMAP4.error, OSError) as e:
        mensajes, error = [], f'No se pudo leer el correo: {e}'[:300]
    if error != cuenta.ultimo_error:
        type(cuenta).objects.filter(pk=cuenta.pk).update(ultimo_error=error)
    vistos = set(CorreoLeido.objects.filter(recibido__gte=desde - timedelta(days=1)).values_list('message_id', flat=True))
    for msg in mensajes:
        d = analizar(msg)
        if d['message_id'] in vistos or not remitente_permitido(d['remitente'], permitidos):
            continue
        firma = firma_valida(msg, d['remitente'].rsplit('@', 1)[-1])
        try:
            with transaction.atomic():  # savepoint: si otra pantalla lo registró a la vez, no rompe la transacción
                CorreoLeido.objects.create(
                    message_id=d['message_id'], remitente=d['remitente'], asunto=d['asunto'], recibido=d['fecha'] or ahora,
                    monto=d['monto'], pagador=d['pagador'], glosa=d['glosa'], firma_ok=firma,
                    texto='' if d['monto'] is not None else d['texto'],  # el texto solo se guarda si no se pudo leer
                )
        except IntegrityError:
            continue  # otra pantalla lo registró al mismo tiempo
    return emparejar(sucursal, cuenta)


def emparejar(sucursal, cuenta):
    """Asigna los avisos válidos sin usar a cobros en espera: por código en la glosa o, si hay uno solo con ese monto, a ese."""
    from .views.qr import finalizar  # evita import circular

    ahora = timezone.now()
    confirmados = []
    avisos = CorreoLeido.objects.filter(cobro__isnull=True, monto__isnull=False, recibido__gte=ahora - VENTANA_COBRO - TOLERANCIA_RELOJ)
    if cuenta.exigir_firma:
        avisos = avisos.filter(firma_ok=True)
    for aviso in avisos.order_by('recibido'):
        candidatos = [c for c in CobroQR.objects.filter(estado=CobroQR.Estado.ESPERANDO, monto=aviso.monto, creado__gte=ahora - VENTANA_COBRO)
                      if aviso.recibido >= c.creado - TOLERANCIA_RELOJ]
        por_codigo = [c for c in candidatos if c.codigo and re.search(rf'\b{re.escape(c.codigo)}\b', aviso.glosa)]
        elegido = por_codigo[0] if len(por_codigo) == 1 else (candidatos[0] if len(candidatos) == 1 else None)
        if elegido:
            pago, _ = finalizar(elegido, aviso=aviso, usuario=None)
            if pago:
                confirmados.append(elegido)
    return confirmados
