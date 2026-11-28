from io import BytesIO
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.validators import RegexValidator
from PIL import Image, ImageOps

MAX_IMAGEN_MB = 8

solo_letras = RegexValidator(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ' .-]+$", 'Solo se permiten letras.')
solo_telefono = RegexValidator(r'^\+?\d{7,15}$', 'Solo números (7 a 15 dígitos, puede empezar con +).')


def validar_tamano(archivo):
    if archivo.size > MAX_IMAGEN_MB * 1024 * 1024:
        raise ValidationError(f'La imagen pesa más de {MAX_IMAGEN_MB} MB.')


def reducir_imagen(archivo, lado=800):
    """Fotos del celular (4-10 MB) -> JPEG de máx. 800 px, para que la carta cargue rápido."""
    img = ImageOps.exif_transpose(Image.open(archivo)).convert('RGB')
    img.thumbnail((lado, lado))
    buf = BytesIO()
    img.save(buf, 'JPEG', quality=82, optimize=True)
    return ContentFile(buf.getvalue(), name=f'{Path(archivo.name).stem}.jpg')
