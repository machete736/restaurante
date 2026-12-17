"""
Íconos de cada sucursal, sacados de su logo: pestaña de la PC (favicon), ícono del celular y la tableta
(Android e iPhone) y el manifiesto para instalar el sistema como app con el nombre y los colores de la sucursal.

Se arman al pedirlos (no se guardan archivos) y quedan en caché. El logo se centra sin deformarlo; lo que sobra
queda transparente. El iPhone y el ícono adaptable de Android pintan de negro lo transparente: ahí va fondo blanco.
Sin logo (o con un logo que no abre) se dibuja un plato con cubiertos en el color principal de la sucursal.
"""
import hashlib
from io import BytesIO

from django.conf import settings
from django.core.cache import cache
from django.http import Http404, HttpResponse, JsonResponse
from django.urls import reverse
from PIL import Image, ImageDraw, ImageOps

from .models import Configuracion

BLANCO = (255, 255, 255, 255)
MAX_LADO_ORIGEN = 2048
SEGUNDOS = 24 * 3600
COLOR_POR_DEFECTO = '#e8590c'

# nombre: (lado, fondo, margen). margen = parte de cada borde que queda libre.
ICONOS = {
    'favicon-16x16.png': (16, None, 0),
    'favicon-32x32.png': (32, None, 0),
    'apple-touch-icon.png': (180, BLANCO, 0.06),
    'icon-192.png': (192, None, 0),
    'icon-512.png': (512, None, 0),
    'icon-maskable-512.png': (512, BLANCO, 0.12),  # zona segura de Android
}


def plato_generico(color=COLOR_POR_DEFECTO, lado=1024):
    """Plato con tenedor y cuchillo sobre un círculo del color de la sucursal (dibujado a 4x, para bordes suaves)."""
    g = lado * 4
    img = Image.new('RGBA', (g, g), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = g / 2
    circulo = lambda r, **k: d.ellipse([c - r, c - r, c + r, c + r], **k)
    circulo(g * 0.48, fill=color)
    circulo(g * 0.25, fill='white')
    circulo(g * 0.19, outline=color, width=round(g * 0.012))
    blanco, ancho = 'white', g * 0.028
    # Tenedor (izquierda): tres dientes y el mango
    x = g * 0.17
    for dx in (-1.6, 0, 1.6):
        d.rounded_rectangle([x + dx * ancho - ancho / 2, g * 0.27, x + dx * ancho + ancho / 2, g * 0.42], ancho / 2, fill=blanco)
    d.rounded_rectangle([x - ancho * 2.1, g * 0.40, x + ancho * 2.1, g * 0.47], ancho, fill=blanco)
    d.rounded_rectangle([x - ancho * 0.8, g * 0.44, x + ancho * 0.8, g * 0.74], ancho * 0.8, fill=blanco)
    # Cuchillo (derecha): hoja y mango
    x = g * 0.83
    d.chord([x - ancho * 2.6, g * 0.27, x + ancho * 1.4, g * 0.60], 270, 90, fill=blanco)
    d.rounded_rectangle([x - ancho * 0.8, g * 0.44, x + ancho * 0.8, g * 0.74], ancho * 0.8, fill=blanco)
    return img.resize((lado, lado), Image.LANCZOS)


def abrir_logo(conf):
    """Imagen RGBA del logo, recortada a lo que tiene dibujo; None si no hay o no abre."""
    if conf is None or not conf.logo:
        return None
    try:
        with conf.logo.open('rb') as archivo:
            img = Image.open(archivo)
            img.draft('RGB', (MAX_LADO_ORIGEN, MAX_LADO_ORIGEN))
            img = ImageOps.exif_transpose(img).convert('RGBA')
    except Exception:  # archivo que falta o que no es imagen: se dibuja el plato
        return None
    img.thumbnail((MAX_LADO_ORIGEN, MAX_LADO_ORIGEN))
    caja = img.getchannel('A').getbbox()
    return img.crop(caja) if caja else None


def hacer_icono(origen, lado, fondo=None, margen=0.0):
    """Cuadrado de `lado` px con el logo centrado y sin deformar (agranda o achica)."""
    lienzo = Image.new('RGBA', (lado, lado), fondo or (0, 0, 0, 0))
    interior = max(1, round(lado * (1 - 2 * margen)))
    escala = interior / max(origen.size)
    ancho, alto = max(1, round(origen.width * escala)), max(1, round(origen.height * escala))
    logo = origen.resize((ancho, alto), Image.LANCZOS)
    lienzo.alpha_composite(logo, ((lado - ancho) // 2, (lado - alto) // 2))
    return lienzo


def _color(conf):
    return getattr(conf, 'color_principal', None) or COLOR_POR_DEFECTO


def _version(conf):
    """Cambia cuando cambia el logo (o el color, si no hay logo): va en los links para que el navegador no use el viejo."""
    base = conf.logo.name if conf is not None and conf.logo else f'plato{_color(conf)}'
    return hashlib.md5(base.encode()).hexdigest()[:8]


def _conf(sucursal_id):
    """Configuración de cualquier sucursal, sin el filtro por sucursal (los logos son públicos)."""
    if sucursal_id is None:
        return None
    return Configuracion.objects.filter(sucursal_id=sucursal_id).select_related('sucursal__empresa').first()


def icono(request, nombre, sucursal_id=None):
    if nombre not in ICONOS and nombre != 'favicon.ico':
        raise Http404
    conf = _conf(sucursal_id)
    clave = f'icono:{sucursal_id or "-"}:{_version(conf)}:{nombre}'
    datos = cache.get(clave)
    if datos is None:
        origen = abrir_logo(conf) or plato_generico(_color(conf))
        buf = BytesIO()
        if nombre == 'favicon.ico':
            hacer_icono(origen, 48).save(buf, 'ICO', sizes=[(16, 16), (32, 32), (48, 48)])
        else:
            hacer_icono(origen, *ICONOS[nombre]).save(buf, 'PNG', optimize=True)
        datos = buf.getvalue()
        cache.set(clave, datos, SEGUNDOS)
    respuesta = HttpResponse(datos, content_type='image/x-icon' if nombre == 'favicon.ico' else 'image/png')
    respuesta['Cache-Control'] = f'public, max-age={SEGUNDOS}'
    return respuesta


def links(conf):
    """Rutas de los íconos y del manifiesto de la sucursal de `conf` (genéricos si no está guardada)."""
    sucursal_id = conf.sucursal_id if conf is not None and conf.pk else None
    v = _version(conf if sucursal_id else None)
    if sucursal_id:
        ruta = lambda n: reverse('pwa_icono_sucursal', args=[sucursal_id, n]) + f'?v={v}'
    else:
        ruta = lambda n: reverse('pwa_icono', args=[n]) + f'?v={v}'
    rutas = {n.split('.')[0].replace('-', '_'): ruta(n) for n in [*ICONOS, 'favicon.ico']}
    rutas['manifiesto'] = (reverse('pwa_manifiesto_sucursal', args=[sucursal_id]) if sucursal_id
                           else reverse('pwa_manifiesto')) + f'?v={v}'
    return rutas


def manifiesto(request, sucursal_id=None):
    conf = _conf(sucursal_id)
    if sucursal_id is not None and conf is None:
        raise Http404
    iconos = links(conf)
    nombre = conf.nombre if conf else settings.SAAS_NOMBRE
    corto = nombre if len(nombre) <= 15 else nombre[:14].rstrip() + '…'
    inicio = f'/{conf.sucursal.empresa.slug}/' if conf else '/'
    datos = {
        'id': f'{inicio}#{sucursal_id}' if conf else inicio,
        'name': nombre,
        'short_name': corto,
        'description': 'Mesas, pedidos, cocina y caja del restaurante.',
        'lang': 'es',
        'start_url': inicio,
        'scope': '/',
        'display': 'standalone',
        'orientation': 'any',
        'background_color': getattr(conf, 'color_lateral', None) or '#16181d',
        'theme_color': getattr(conf, 'color_lateral', None) or '#16181d',
        'icons': [
            {'src': iconos['icon_192'], 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
            {'src': iconos['icon_512'], 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
            {'src': iconos['icon_maskable_512'], 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'},
        ],
    }
    respuesta = JsonResponse(datos, json_dumps_params={'ensure_ascii': False})
    respuesta['Content-Type'] = 'application/manifest+json'
    respuesta['Cache-Control'] = 'public, max-age=3600'
    return respuesta
