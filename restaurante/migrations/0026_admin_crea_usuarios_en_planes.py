"""El administrador de la sucursal crea, edita y elimina sus usuarios también en Emprendedor y Estándar
(dentro del límite de usuarios activos del plan). El dueño del SaaS puede volver a quitarlo en Plataforma → Planes."""
from django.db import migrations


def adelante(apps, schema_editor):
    apps.get_model('restaurante', 'Plan').objects.filter(nombre__in=['Emprendedor', 'Estándar']).update(admin_crea_usuarios=True)


def atras(apps, schema_editor):
    apps.get_model('restaurante', 'Plan').objects.filter(nombre__in=['Emprendedor', 'Estándar']).update(admin_crea_usuarios=False)


class Migration(migrations.Migration):
    dependencies = [('restaurante', '0025_contingencia_producto_sin')]
    operations = [migrations.RunPython(adelante, atras)]
