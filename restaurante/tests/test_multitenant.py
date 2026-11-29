"""Multi-tenant: ninguna sucursal ve ni toca datos de otra; planes, login por empresa y panel del dueño del SaaS."""
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.urls import reverse
from django.utils import timezone

from .. import tenant
from ..models import (Categoria, Configuracion, Egreso, Empresa, Mesa, Pago, Pedido, PedidoItem, Perfil, Plan, Plato, Reserva,
                      Sucursal, Turno)
from ..urls import urlpatterns
from .base import Base


class AislamientoTests(Base):
    """Otra empresa con datos propios: el admin de la primera no debe verlos ni poder abrirlos por id."""

    def setUp(self):
        super().setUp()
        self.otra_empresa = Empresa.objects.create(nombre='Competencia', slug='competencia')
        self.otra = Sucursal.objects.create(empresa=self.otra_empresa, nombre='Central', plan=Plan.objects.get(nombre='Avanzado'))
        with tenant.en_sucursal(self.otra):
            jefe = self.miembro(User.objects.create_user('jefe_b'), self.otra)
            cat = Categoria.objects.create(nombre='Secretos')
            self.plato_b = Plato.objects.create(categoria=cat, nombre='PlatoSecretoB', precio=10)
            self.mesa_b = Mesa.objects.create(numero=1)  # mismo número que la mesa de la primera: permitido
            self.pedido_b = Pedido.objects.create(mesa=self.mesa_b)
            self.item_b = PedidoItem.objects.create(pedido=self.pedido_b, plato=self.plato_b, estado=PedidoItem.Estado.EN_COCINA)
            self.turno_b = Turno.objects.create(cajero=jefe)  # su propia caja abierta, a la vez que la de la primera
            self.llevar_b = Pedido.objects.create(tipo=Pedido.Tipo.LLEVAR, cliente='ClienteSecretoB')
            self.pago_b = Pago.objects.create(pedido=self.llevar_b, turno=self.turno_b, metodo='qr', monto=Decimal('99'))
            self.egreso_b = Egreso.objects.create(categoria='gas', descripcion='EgresoSecretoB', monto=5, metodo='efectivo', registrado_por=jefe)
            self.reserva_b = Reserva.objects.create(cliente='ReservaSecretaB', fecha=timezone.localdate(), hora='20:00', personas=2)
        self.admin_a = self.admin()

    def test_los_managers_filtran_por_sucursal(self):
        self.assertEqual(list(Plato.objects.values_list('nombre', flat=True)).count('PlatoSecretoB'), 0)
        self.assertFalse(Pedido.objects.filter(pk=self.pedido_b.pk).exists())
        self.assertFalse(PedidoItem.objects.filter(pk=self.item_b.pk).exists())
        self.assertFalse(Pago.objects.filter(pk=self.pago_b.pk).exists())
        self.assertEqual(Turno.abierta().sucursal, self.sucursal)
        with tenant.en_sucursal(self.otra):
            self.assertEqual(Turno.abierta(), self.turno_b)

    def test_pantallas_no_muestran_datos_de_otra_sucursal(self):
        for url in ['dashboard', 'mesas', 'entregas', 'reservas', 'cocina', 'caja', 'egresos', 'reportes', 'platos_gestion',
                    'mesas_gestion', 'usuarios', 'turnos']:
            r = self.client.get(reverse(url))
            self.assertEqual(r.status_code, 200, url)
            for secreto in ['PlatoSecretoB', 'ClienteSecretoB', 'EgresoSecretoB', 'ReservaSecretaB', 'jefe_b']:
                self.assertNotContains(r, secreto, msg_prefix=url)

    def test_ids_de_otra_sucursal_no_se_abren(self):
        """Cada URL con id, apuntando a un registro de la otra sucursal: nunca 200 ni cambios."""
        ids = {'pedido': self.pedido_b.pk, 'recibo': self.pago_b.pk, 'corte': self.turno_b.pk, 'reserva_editar': self.reserva_b.pk,
               'reserva_estado': self.reserva_b.pk, 'egreso_borrar': self.egreso_b.pk, 'plato_editar': self.plato_b.pk,
               'plato_disponible': self.plato_b.pk, 'cambiar_cantidad': self.item_b.pk, 'mesa_editar': self.mesa_b.pk}
        for p in urlpatterns:
            if not p.name or 'pk' not in p.pattern.converters and 'mesa_id' not in p.pattern.converters:
                continue
            if p.name.startswith(('empresa_', 'sucursal_', 'plan_')):
                continue  # panel SaaS: solo superusuario (ver PlataformaTests)
            kwargs = {'mesa_id': self.mesa_b.pk} if 'mesa_id' in p.pattern.converters else {'pk': ids.get(p.name, self.pedido_b.pk)}
            url = reverse(p.name, kwargs=kwargs)
            for metodo in ('get', 'post'):
                r = getattr(self.client, metodo)(url, {'items': [self.item_b.pk], 'metodo_pago': 'efectivo', 'delta': '1', 'estado': 'cancelada'})
                self.assertIn(r.status_code, (302, 403, 404, 405), f'{metodo.upper()} {url} -> {r.status_code}')
        with tenant.en_sucursal(self.otra):
            self.assertTrue(Plato.objects.get(pk=self.plato_b.pk).disponible)
            self.assertEqual(Reserva.objects.get(pk=self.reserva_b.pk).estado, 'pendiente')
            self.assertTrue(Egreso.objects.filter(pk=self.egreso_b.pk).exists())
            self.assertEqual(Pago.objects.filter(pedido=self.pedido_b).count(), 0)
            self.assertEqual(PedidoItem.objects.get(pk=self.item_b.pk).cantidad, 1)
            self.assertEqual(Pedido.objects.filter(mesa=self.mesa_b).count(), 1)  # "abrir" su mesa no creó nada
            self.assertEqual(PedidoItem.objects.get(pk=self.item_b.pk).estado, PedidoItem.Estado.EN_COCINA)  # cocina no la marcó lista

    def test_formularios_no_ofrecen_opciones_de_otra_sucursal(self):
        r = self.client.get(reverse('reserva_nueva'))
        self.assertNotIn(self.mesa_b, list(r.context['form'].fields['mesa'].queryset))
        r = self.client.get(reverse('plato_nuevo'))
        self.assertEqual([c.nombre for c in r.context['form'].fields['categoria'].queryset], ['Fondos'])
        r = self.client.post(reverse('agregar_item', args=[Pedido.objects.create(mesa=self.mesa).pk]), {'plato': self.plato_b.pk, 'cantidad': 1})
        self.assertFalse(PedidoItem.objects.filter(plato=self.plato_b).exclude(pk=self.item_b.pk).exists())

    def test_mover_mesa_a_mesa_de_otra_sucursal_no_se_puede(self):
        pedido = Pedido.objects.create(mesa=self.mesa)
        self.client.post(reverse('mover_mesa', args=[pedido.pk]), {'mesa': self.mesa_b.pk})
        pedido.refresh_from_db()
        self.assertEqual(pedido.mesa, self.mesa)

    def test_cada_sucursal_tiene_su_configuracion(self):
        conf = Configuracion.actual()
        conf.nombre = 'Sucursal A'
        conf.save()
        with tenant.en_sucursal(self.otra):
            self.assertEqual(Configuracion.actual().nombre, 'Competencia')


class MismaEmpresaTests(Base):
    """Dos sucursales de una empresa: carta compartida, mesas y caja separadas; el dueño entra a las dos."""

    def setUp(self):
        super().setUp()
        self.norte = Sucursal.objects.create(empresa=self.empresa, nombre='Norte', plan=Plan.objects.get(nombre='Estándar'))

    def test_carta_compartida_y_mesas_separadas(self):
        with tenant.en_sucursal(self.norte):
            self.assertIn(self.lomo, Plato.objects.all())
            self.assertFalse(Mesa.objects.exists())
            Mesa.objects.create(numero=1)
        self.assertEqual(Mesa.objects.count(), 1)

    def test_dueno_cambia_de_sucursal(self):
        dueno = self.miembro(User.objects.create_user('pepe', password='x'), dueno=True)
        self.client.force_login(dueno)
        r = self.client.get(reverse('inicio'))
        self.assertRedirects(r, reverse('elegir_sucursal'))
        self.client.post(reverse('elegir_sucursal'), {'sucursal': self.norte.pk})
        r = self.client.get(reverse('mesas_gestion'))
        self.assertEqual(r.context['sucursal'], self.norte)
        self.assertContains(r, 'Principal')  # aparece en el selector para volver
        self.client.post(reverse('cambiar_sucursal'), {'sucursal': self.sucursal.pk})
        self.assertEqual(self.client.get(reverse('mesas_gestion')).context['sucursal'], self.sucursal)

    def test_empleado_no_puede_pasarse_a_otra_sucursal(self):
        self.usuario('Mesero')
        self.client.post(reverse('cambiar_sucursal'), {'sucursal': self.norte.pk})
        self.client.post(reverse('elegir_sucursal'), {'sucursal': self.norte.pk})
        self.assertEqual(self.client.get(reverse('mesas')).context['sucursal'], self.sucursal)


class IngresoTests(Base):
    def test_login_por_direccion_de_la_empresa(self):
        u = self.miembro(User.objects.create_user('ana', password='x'))
        u.groups.add(Group.objects.get(name='Mesero'))
        r = self.client.get(reverse('ingreso_empresa', args=['resto']))
        self.assertContains(r, 'Resto')
        r = self.client.post(reverse('ingreso_empresa', args=['resto']), {'username': 'ana', 'password': 'x'})
        self.assertRedirects(r, reverse('inicio'), fetch_redirect_response=False)

    def test_usuario_de_otra_empresa_no_entra_por_esa_direccion(self):
        Empresa.objects.create(nombre='Otra', slug='otra')
        self.miembro(User.objects.create_user('ana', password='x'))
        r = self.client.post(reverse('ingreso_empresa', args=['otra']), {'username': 'ana', 'password': 'x'})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_empresa_suspendida_no_entra_y_la_sesion_abierta_se_cierra(self):
        u = self.usuario('Mesero')
        self.empresa.activa = False
        self.empresa.save()
        r = self.client.get(reverse('mesas'), follow=True)
        self.assertContains(r, 'suspendida')
        self.assertNotIn('_auth_user_id', self.client.session)
        r = self.client.post(reverse('login'), {'username': u.username, 'password': 'x'})
        self.assertContains(r, 'suspendida')

    def test_salir_vuelve_al_login_de_la_empresa(self):
        u = self.miembro(User.objects.create_user('ana', password='x'))
        self.client.post(reverse('ingreso_empresa', args=['resto']), {'username': 'ana', 'password': 'x'})
        self.assertRedirects(self.client.post(reverse('logout')), reverse('ingreso_empresa', args=['resto']))
        self.assertTrue(u.pk)

    def test_usuario_sin_sucursal_no_ve_nada(self):
        u = User.objects.create_user('suelto', password='x')
        u.groups.add(Group.objects.get(name='Mesero'))
        self.client.force_login(u)
        self.assertRedirects(self.client.get(reverse('mesas')), reverse('elegir_sucursal'))


class PlanesTests(Base):
    def test_admin_sin_permiso_no_crea_usuarios(self):
        estandar = Plan.objects.get(nombre='Estándar')
        estandar.admin_crea_usuarios = False  # el dueño del SaaS se lo quitó al plan
        estandar.save()
        self.sucursal.plan = estandar
        self.sucursal.save()
        self.admin()
        self.assertEqual(self.client.get(reverse('usuario_nuevo')).status_code, 403)
        self.assertContains(self.client.get(reverse('usuarios')), 'proveedor del sistema')
        # El dueño del SaaS se lo habilita:
        self.sucursal.admin_crea_usuarios = True
        self.sucursal.save()
        self.assertEqual(self.client.get(reverse('usuario_nuevo')).status_code, 200)

    def test_limite_de_usuarios_del_plan(self):
        plan = Plan.objects.get(nombre='Emprendedor')  # 1 usuario
        self.sucursal.plan = plan
        self.sucursal.admin_crea_usuarios = True
        self.sucursal.save()
        dueno = self.miembro(User.objects.create_user('dueno', password='x'), dueno=True)  # el dueño no cuenta
        dueno.groups.add(Group.objects.get(name='Administrador'))
        self.client.force_login(dueno)
        datos = {'first_name': 'Ana', 'last_name': 'Paz', 'is_active': 'on', 'rol': 'Caja', 'password': 'ClaveSegura.2026'}
        self.client.post(reverse('usuario_nuevo'), {**datos, 'username': 'ana'})
        r = self.client.post(reverse('usuario_nuevo'), {**datos, 'username': 'beto'})
        self.assertContains(r, 'como máximo 1 usuario')
        self.assertFalse(User.objects.filter(username='beto').exists())
        # Inactivo sí se puede crear (no ocupa cupo), pero no reactivarlo.
        self.client.post(reverse('usuario_nuevo'), {**datos, 'username': 'beto', 'is_active': ''})
        beto = User.objects.get(username='beto')
        r = self.client.post(reverse('usuario_editar', args=[beto.pk]), {**datos, 'username': 'beto', 'password': ''})
        self.assertContains(r, 'como máximo 1 usuario')

    def test_usuario_creado_queda_en_la_sucursal(self):
        self.admin()
        self.client.post(reverse('usuario_nuevo'), {'username': 'ana', 'first_name': 'Ana', 'last_name': 'Paz', 'is_active': 'on',
                                                    'rol': 'Mesero', 'password': 'ClaveSegura.2026'})
        perfil = Perfil.objects.get(usuario__username='ana')
        self.assertEqual((perfil.empresa, list(perfil.sucursales.all()), perfil.dueno), (self.empresa, [self.sucursal], False))


class PlataformaTests(Base):
    def setUp(self):
        super().setUp()
        self.saas = User.objects.create_superuser('marcel', password='x')

    def test_solo_el_superusuario_entra_al_panel(self):
        self.admin()
        self.assertEqual(self.client.get(reverse('plataforma')).status_code, 403)
        self.client.force_login(self.saas)
        self.assertContains(self.client.get(reverse('plataforma')), 'Resto')

    def test_crear_empresa_completa(self):
        self.client.force_login(self.saas)
        r = self.client.post(reverse('empresa_nueva'), {
            'nombre': 'Pollos Don Pepe', 'slug': '', 'contacto': '70000000', 'sucursal': 'Centro',
            'plan': Plan.objects.get(nombre='Emprendedor').pk, 'usuario': 'pepe.donpepe', 'nombre_dueno': 'Pepe', 'clave': 'ClaveSegura.2026',
        })
        self.assertRedirects(r, reverse('plataforma'))
        e = Empresa.objects.get(slug='pollos-don-pepe')
        s = e.sucursales.get()
        perfil = Perfil.objects.get(usuario__username='pepe.donpepe')
        self.assertEqual((s.nombre, s.plan.nombre, perfil.dueno), ('Centro', 'Emprendedor', True))
        self.assertTrue(Configuracion.objects.filter(sucursal=s, nombre='Pollos Don Pepe').exists())

    def test_direccion_reservada_rechazada(self):
        self.client.force_login(self.saas)
        r = self.client.post(reverse('empresa_nueva'), {
            'nombre': 'Caja', 'slug': 'caja', 'sucursal': 'Centro', 'plan': Plan.objects.first().pk,
            'usuario': 'x.caja', 'nombre_dueno': 'Pepe', 'clave': 'ClaveSegura.2026'})
        self.assertIn('slug', r.context['form'].errors)

    def test_cambiar_plan_y_entrar_a_la_sucursal(self):
        self.client.force_login(self.saas)
        self.assertRedirects(self.client.get(reverse('mesas')), reverse('plataforma'))
        basico = Plan.objects.get(nombre='Emprendedor')
        self.client.post(reverse('sucursal_editar', args=[self.sucursal.pk]), {'nombre': 'Principal', 'plan': basico.pk, 'activa': 'on'})
        self.sucursal.refresh_from_db()
        self.assertEqual(self.sucursal.plan, basico)
        self.client.post(reverse('elegir_sucursal'), {'sucursal': self.sucursal.pk})
        r = self.client.get(reverse('usuarios'))
        self.assertEqual((r.status_code, r.context['sucursal']), (200, self.sucursal))
        self.client.get(reverse('salir_de_sucursal'))
        self.assertRedirects(self.client.get(reverse('mesas')), reverse('plataforma'))


class UsuariosDelAdminTests(Base):
    """El administrador de una sucursal Estándar crea y elimina su personal, hasta 5 activos."""

    def setUp(self):
        super().setUp()
        self.sucursal.plan = Plan.objects.get(nombre='Estándar')
        self.sucursal.save()
        self.jefe = self.admin()
        self.datos = {'first_name': 'Ana', 'last_name': 'Paz', 'is_active': 'on', 'rol': 'Mesero', 'password': 'ClaveSegura.2026'}

    def crear(self, nombre):
        return self.client.post(reverse('usuario_nuevo'), {**self.datos, 'username': nombre})

    def test_crea_hasta_cinco_contando_al_admin(self):
        for n in range(4):  # el admin ya es 1 de los 5
            self.crear(f'mozo{n}')
        r = self.crear('sexto')
        self.assertContains(r, 'como máximo 5 usuario')
        self.assertEqual(self.sucursal.usuarios().filter(is_active=True).count(), 5)

    def test_eliminar_sin_historial_borra(self):
        self.crear('nuevo')
        u = User.objects.get(username='nuevo')
        self.client.post(reverse('usuario_eliminar', args=[u.pk]))
        self.assertFalse(User.objects.filter(pk=u.pk).exists())

    def test_eliminar_con_historial_desactiva(self):
        self.crear('mozo')
        u = User.objects.get(username='mozo')
        Pedido.objects.create(mesa=self.mesa, mesero=u)
        self.client.post(reverse('usuario_eliminar', args=[u.pk]))
        u.refresh_from_db()
        self.assertFalse(u.is_active)

    def test_si_trabaja_en_dos_sucursales_solo_se_quita_de_esta(self):
        norte = Sucursal.objects.create(empresa=self.empresa, nombre='Norte', plan=self.sucursal.plan)
        self.crear('mozo')
        u = User.objects.get(username='mozo')
        u.perfil.sucursales.add(norte)
        self.client.post(reverse('usuario_eliminar', args=[u.pk]))
        self.assertEqual(list(u.perfil.sucursales.all()), [norte])

    def test_no_se_elimina_a_si_mismo_ni_a_otro_de_otra_empresa(self):
        self.client.post(reverse('usuario_eliminar', args=[self.jefe.pk]))
        self.assertTrue(User.objects.filter(pk=self.jefe.pk, is_active=True).exists())
        otra = Sucursal.objects.create(empresa=Empresa.objects.create(nombre='O', slug='o'), nombre='X', plan=self.sucursal.plan)
        ajeno = self.miembro(User.objects.create_user('ajeno'), otra)
        self.assertEqual(self.client.post(reverse('usuario_eliminar', args=[ajeno.pk])).status_code, 404)

    def test_usuario_repetido_sin_importar_mayusculas(self):
        self.crear('Juan')
        r = self.crear('juan')
        self.assertContains(r, 'Ese usuario ya existe')


class MismoUsuarioEnOtraEmpresaTests(Base):
    """Cada usuario pertenece a una sola empresa: no se puede repetir, y su login solo abre su empresa."""

    def test_no_se_puede_crear_otra_empresa_con_un_usuario_existente(self):
        self.miembro(User.objects.create_user('pepe', password='ClaveSegura.2026'))
        self.client.force_login(User.objects.create_superuser('saas', password='x'))
        r = self.client.post(reverse('empresa_nueva'), {
            'nombre': 'Otra', 'slug': '', 'sucursal': 'Centro', 'plan': Plan.objects.first().pk,
            'usuario': 'PEPE', 'nombre_dueno': 'Pepe', 'clave': 'ClaveSegura.2026'})
        self.assertIn('usuario', r.context['form'].errors)
        self.assertFalse(Empresa.objects.filter(nombre='Otra').exists())

    def test_misma_clave_en_dos_empresas_cada_uno_entra_a_la_suya(self):
        otra = Empresa.objects.create(nombre='Otra', slug='otra')
        s2 = Sucursal.objects.create(empresa=otra, nombre='Centro', plan=Plan.objects.first())
        a = self.miembro(User.objects.create_user('ana.resto', password='MismaClave.2026'))
        b = self.miembro(User.objects.create_user('ana.otra', password='MismaClave.2026'), s2)
        self.client.post(reverse('ingreso_empresa', args=['otra']), {'username': 'ana.resto', 'password': 'MismaClave.2026'})
        self.assertNotIn('_auth_user_id', self.client.session)  # la de Resto no entra por /otra/
        self.client.post(reverse('ingreso_empresa', args=['otra']), {'username': 'ana.otra', 'password': 'MismaClave.2026'})
        self.assertEqual(int(self.client.session['_auth_user_id']), b.pk)
        self.assertEqual(self.client.get(reverse('inicio'), follow=True).context['sucursal'], s2)
        self.assertNotEqual(a.pk, b.pk)
