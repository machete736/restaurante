"""Formularios del panel del dueño del SaaS."""
from django import forms
from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.utils.text import slugify

from ..models import Configuracion, Empresa, Perfil, Plan, Sucursal, solo_letras
from .comun import Estilo


class EmpresaForm(Estilo, forms.ModelForm):
    class Meta:
        model = Empresa
        fields = ['nombre', 'slug', 'contacto', 'activa']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['slug'].required = False
        self.fields['slug'].help_text = 'Se entra por /dirección/. Vacío: se arma con el nombre.'

    def clean(self):
        datos = super().clean()
        if datos.get('nombre') and not datos.get('slug'):
            datos['slug'] = slugify(datos['nombre'])[:50]
            self.instance.slug = datos['slug']
            if Empresa.objects.filter(slug=datos['slug']).exclude(pk=self.instance.pk).exists():
                self.add_error('slug', 'Ya hay una empresa con esa dirección; escribe otra.')
        return datos


class SucursalForm(Estilo, forms.ModelForm):
    class Meta:
        model = Sucursal
        fields = ['nombre', 'plan', 'activa', 'admin_crea_usuarios']

    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa
        self.fields['plan'].empty_label = 'Elige un plan'
        self.fields['plan'].label_from_instance = lambda p: f'{p.nombre} · Bs {p.precio:.0f}/mes · ' + (
            f'{p.max_usuarios} usuario(s)' if p.max_usuarios else 'usuarios ilimitados')

    def clean_nombre(self):
        nombre = self.cleaned_data['nombre']
        if Sucursal.objects.filter(empresa=self.empresa, nombre__iexact=nombre).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Esa empresa ya tiene una sucursal con ese nombre.')
        return nombre

    def save(self, commit=True):
        s = super().save(commit=False)
        s.empresa = self.empresa
        if commit:
            s.save()
            Configuracion.objects.get_or_create(sucursal=s, defaults={'nombre': self.empresa.nombre})
        return s


class NuevaEmpresaForm(EmpresaForm):
    """Alta completa: empresa + primera sucursal + usuario dueño (administra todas sus sucursales)."""

    sucursal = forms.CharField(label='Nombre de la sucursal', max_length=80, initial='Principal')
    plan = forms.ModelChoiceField(Plan.objects.all(), label='Plan de la sucursal', empty_label='Elige un plan')
    usuario = forms.CharField(label='Usuario del dueño', max_length=150, help_text='Único en todo el sistema; ej.: pepe.donpepe')
    nombre_dueno = forms.CharField(label='Nombre del dueño', max_length=150, validators=[solo_letras])
    clave = forms.CharField(label='Contraseña', widget=forms.PasswordInput(render_value=False))

    class Meta(EmpresaForm.Meta):
        fields = ['nombre', 'slug', 'contacto']

    def clean_usuario(self):
        u = self.cleaned_data['usuario']
        if User.objects.filter(username__iexact=u).exists():
            raise forms.ValidationError('Ese usuario ya existe; prueba agregando el nombre de la empresa (ej. pepe.donpepe).')
        return u

    def clean_clave(self):
        validate_password(self.cleaned_data['clave'])
        return self.cleaned_data['clave']

    @transaction.atomic
    def save(self, commit=True):
        empresa = super().save()
        sucursal = Sucursal.objects.create(empresa=empresa, nombre=self.cleaned_data['sucursal'], plan=self.cleaned_data['plan'])
        Configuracion.objects.create(sucursal=sucursal, nombre=empresa.nombre)
        dueno = User.objects.create_user(self.cleaned_data['usuario'], password=self.cleaned_data['clave'],
                                         first_name=self.cleaned_data['nombre_dueno'])
        dueno.groups.add(Group.objects.get_or_create(name='Administrador')[0])
        perfil = Perfil.objects.create(usuario=dueno, empresa=empresa, dueno=True)
        perfil.sucursales.add(sucursal)
        return empresa


class PlanForm(Estilo, forms.ModelForm):
    class Meta:
        model = Plan
        fields = ['nombre', 'descripcion', 'precio', 'max_usuarios', 'mesas', 'inventario', 'reportes_avanzados',
                  'facturacion', 'admin_crea_usuarios', 'orden']
