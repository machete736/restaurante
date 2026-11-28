"""Pedidos para llevar / delivery ya cerrados antes de existir el tablero de entregas: se dan por entregados."""
from django.db import migrations
from django.db.models import F


def marcar(apps, schema_editor):
    Pedido = apps.get_model('restaurante', 'Pedido')
    viejos = Pedido.objects.filter(tipo__in=['llevar', 'delivery'], entregado_en__isnull=True).exclude(estado='abierto')
    viejos.filter(cerrado_en__isnull=False).update(entregado_en=F('cerrado_en'))
    viejos.filter(cerrado_en__isnull=True).update(entregado_en=F('actualizado'))


class Migration(migrations.Migration):

    dependencies = [
        ('restaurante', '0014_delivery_reservas_modo_cocina'),
    ]

    operations = [
        migrations.RunPython(marcar, migrations.RunPython.noop),
    ]
