import re
from urllib.parse import quote

from django import template

register = template.Library()

AVISOS = {
    'listo': '¡Hola! Tu pedido de {nombre} ya está listo ✅',
    'en_camino': '¡Hola! Tu pedido de {nombre} ya está en camino 🛵',
}


@register.filter
def whatsapp(telefono, codigo_pais='591'):
    """Enlace wa.me para un teléfono. Números locales (sin +) llevan el código de país adelante."""
    digitos = re.sub(r'\D', '', telefono or '')
    if not digitos:
        return ''
    if not (telefono or '').strip().startswith('+') and not digitos.startswith(str(codigo_pais)):
        digitos = f'{codigo_pais}{digitos}'
    return f'https://wa.me/{digitos}'


@register.simple_tag(takes_context=True)
def aviso_whatsapp(context, telefono, tipo):
    """Enlace de WhatsApp con el aviso ya escrito (pedido listo / en camino)."""
    conf = context['conf']
    url = whatsapp(telefono, conf.codigo_pais)
    return f'{url}?text={quote(AVISOS[tipo].format(nombre=conf.nombre))}' if url else ''


@register.filter
def iconos_pwa(conf):
    """Rutas de los íconos (PC, celular, tableta) y del manifiesto de la sucursal de `conf`."""
    from ..iconos import links
    from ..models import Configuracion
    if not isinstance(conf, Configuracion):  # una pantalla que use `conf` para otra cosa
        conf = Configuracion.actual()
    return links(conf)
