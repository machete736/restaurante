"""Planes iniciales y paso de los datos existentes a la primera empresa / sucursal.

- Planes: Emprendedor (1 usuario), Estándar (5), Avanzado (ilimitado + facturación).
- Todo lo que había queda en la empresa (nombre de la configuración actual) / sucursal "Principal" (plan Avanzado).
- Usuarios que no son superusuario: pertenecen a esa empresa y sucursal. Los que eran administradores
  (is_staff) pasan al grupo "Administrador" y quedan como dueños; ya no usan is_staff (eso queda
  para el dueño del SaaS, que es el superusuario).
"""
from django.db import migrations
from django.utils.text import slugify

PLANES = [
    dict(nombre='Emprendedor', descripcion='Sistema punto de venta básico', precio=150, max_usuarios=1, mesas=False,
         inventario=False, reportes_avanzados=False, facturacion=False, admin_crea_usuarios=False, orden=1),
    dict(nombre='Estándar', descripcion='Sistema punto de venta avanzado', precio=200, max_usuarios=5, mesas=True,
         inventario=True, reportes_avanzados=True, facturacion=False, admin_crea_usuarios=False, orden=2),
    dict(nombre='Avanzado', descripcion='POS avanzado + facturación', precio=250, max_usuarios=None, mesas=True,
         inventario=True, reportes_avanzados=True, facturacion=True, admin_crea_usuarios=True, orden=3),
]


def adelante(apps, schema_editor):
    Plan = apps.get_model('restaurante', 'Plan')
    Empresa = apps.get_model('restaurante', 'Empresa')
    Sucursal = apps.get_model('restaurante', 'Sucursal')
    Perfil = apps.get_model('restaurante', 'Perfil')
    Configuracion = apps.get_model('restaurante', 'Configuracion')
    Group = apps.get_model('auth', 'Group')
    User = apps.get_model('auth', 'User')

    planes = {p['nombre']: Plan.objects.get_or_create(nombre=p['nombre'], defaults=p)[0] for p in PLANES}
    Group.objects.get_or_create(name='Administrador')

    modelos = ['Mesa', 'Pedido', 'Turno', 'Egreso', 'Reserva', 'Categoria']
    hay_datos = User.objects.filter(is_superuser=False).exists() or Configuracion.objects.exists() or any(
        apps.get_model('restaurante', m).objects.exists() for m in modelos)
    if not hay_datos:
        return  # base nueva: el dueño del SaaS crea las empresas desde /plataforma/

    conf = Configuracion.objects.first()
    nombre = (conf.nombre if conf else '') or 'Mi Restaurante'
    empresa = Empresa.objects.create(nombre=nombre, slug=slugify(nombre)[:50] or 'mi-restaurante')
    sucursal = Sucursal.objects.create(empresa=empresa, nombre='Principal', plan=planes['Avanzado'])

    for m in ['Mesa', 'Pedido', 'Turno', 'Egreso', 'Reserva']:
        apps.get_model('restaurante', m).objects.update(sucursal=sucursal)
    apps.get_model('restaurante', 'Categoria').objects.update(empresa=empresa)
    if conf:
        # La fila vieja tenía pk=1 fijo (la secuencia de PostgreSQL nunca avanzó): se vuelve a crear con un id nuevo.
        Configuracion.objects.all().delete()
        conf.pk = None
        conf.sucursal = sucursal
        conf.save()

    admin = Group.objects.get(name='Administrador')
    for u in User.objects.filter(is_superuser=False):
        perfil = Perfil.objects.create(usuario=u, empresa=empresa, dueno=u.is_staff)
        perfil.sucursales.add(sucursal)
        if u.is_staff:
            u.groups.add(admin)
            u.is_staff = False
            u.save(update_fields=['is_staff'])


class Migration(migrations.Migration):
    dependencies = [
        ('restaurante', '0017_multitenant'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [migrations.RunPython(adelante, migrations.RunPython.noop)]
