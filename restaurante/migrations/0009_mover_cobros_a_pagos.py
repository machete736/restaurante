"""Antes un pedido tenía un único cobro guardado en sus propios campos; ahora cada cobro es un Pago."""
from django.db import migrations


def mover(apps, schema_editor):
    Pedido = apps.get_model('restaurante', 'Pedido')
    Pago = apps.get_model('restaurante', 'Pago')
    for p in Pedido.objects.filter(estado='pagado'):
        items = list(p.items.all())
        monto = p.costo_envio + sum(i.cantidad * i.precio_unitario for i in items)
        pago = Pago.objects.create(
            pedido=p, turno_id=p.turno_id, metodo=p.metodo_pago or 'efectivo', monto=monto,
            costo_envio=p.costo_envio, recibido=p.monto_recibido,
        )
        if p.pagado_en:  # creado es auto_now_add: se corrige la fecha real del cobro después de crear
            Pago.objects.filter(pk=pago.pk).update(creado=p.pagado_en)
        p.items.update(pago=pago)
        Pedido.objects.filter(pk=p.pk).update(cerrado_en=p.pagado_en)


def revertir(apps, schema_editor):
    Pedido = apps.get_model('restaurante', 'Pedido')
    Pago = apps.get_model('restaurante', 'Pago')
    for pago in Pago.objects.order_by('creado'):
        Pedido.objects.filter(pk=pago.pedido_id).update(
            turno_id=pago.turno_id, metodo_pago=pago.metodo, monto_recibido=pago.recibido, pagado_en=pago.creado,
        )
    apps.get_model('restaurante', 'PedidoItem').objects.update(pago=None)
    Pago.objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ('restaurante', '0008_pagos_egresos'),
    ]

    operations = [
        migrations.RunPython(mover, revertir),
    ]
