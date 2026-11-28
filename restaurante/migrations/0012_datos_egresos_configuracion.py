from django.conf import settings
from django.db import migrations
from django.utils import timezone

CATEGORIAS = {'compra': 'insumos', 'servicio': 'servicios'}


def adelante(apps, schema_editor):
    Egreso = apps.get_model('restaurante', 'Egreso')
    for e in Egreso.objects.all():
        e.metodo = 'caja' if e.sale_de_caja else 'efectivo'
        e.categoria = CATEGORIAS.get(e.categoria, e.categoria)
        e.fecha = timezone.localdate(e.creado)
        e.save(update_fields=['metodo', 'categoria', 'fecha'])
    apps.get_model('restaurante', 'Configuracion').objects.get_or_create(pk=1, defaults={
        'nombre': getattr(settings, 'RESTAURANTE_NOMBRE', 'Mi Restaurante'),
        'ciudad': getattr(settings, 'RESTAURANTE_CIUDAD', 'Bolivia'),
    })


def atras(apps, schema_editor):
    Egreso = apps.get_model('restaurante', 'Egreso')
    inverso = {v: k for k, v in CATEGORIAS.items()}
    for e in Egreso.objects.all():
        e.sale_de_caja = e.metodo == 'caja'
        e.categoria = inverso.get(e.categoria, e.categoria if e.categoria in ('sueldo', 'otro') else 'otro')
        e.save(update_fields=['sale_de_caja', 'categoria'])


class Migration(migrations.Migration):

    dependencies = [
        ('restaurante', '0011_configuracion_llevar_egresos'),
    ]

    operations = [
        migrations.RunPython(adelante, atras),
    ]
