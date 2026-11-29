from django import forms
from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password

from ..models import Perfil, solo_letras
from .comun import Estilo

ROLES = [('Mesero', 'Mesero'), ('Cocina', 'Cocina'), ('Caja', 'Caja'), ('Administrador', 'Administrador')]


class UsuarioForm(Estilo, forms.ModelForm):
    rol = forms.ChoiceField(choices=ROLES)
    password = forms.CharField(label='Contraseña', required=False, widget=forms.PasswordInput(render_value=False))

    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'is_active']
        labels = {'username': 'Usuario', 'first_name': 'Nombre', 'last_name': 'Apellido', 'is_active': 'Activo'}

    def __init__(self, *args, editor, sucursal, **kwargs):
        super().__init__(*args, **kwargs)
        self.editor, self.sucursal = editor, sucursal
        self.fields['username'].help_text = 'Único en todo el sistema; ej.: juan.donpepe'
        for campo in ['first_name', 'last_name']:
            self.fields[campo].required = True
            self.fields[campo].validators.append(solo_letras)
        nuevo = self.instance.pk is None
        self.fields['password'].required = nuevo
        if not nuevo:
            self.fields['password'].help_text = 'Déjala vacía para no cambiarla.'
            u = self.instance
            grupos = set(u.groups.values_list('name', flat=True))
            self.initial['rol'] = 'Administrador' if 'Administrador' in grupos else (next(iter(grupos), 'Mesero'))

    def clean_username(self):
        # Único sin importar mayúsculas: "Juan" y "juan" serían la misma persona para quien inicia sesión.
        nombre = self.cleaned_data['username']
        if User.objects.filter(username__iexact=nombre).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Ese usuario ya existe en el sistema; prueba agregando el nombre del local (ej. juan.donpepe).')
        return nombre

    def clean(self):
        datos = super().clean()
        if self.instance.pk == self.editor.pk and (datos.get('rol') != 'Administrador' or not datos.get('is_active')):
            raise forms.ValidationError('No puedes quitarte el rol de administrador ni desactivarte a ti mismo.')
        # Límite de usuarios del plan: cuenta al crear uno activo o al reactivar uno.
        estaba_activo = self.instance.pk is not None and User.objects.filter(pk=self.instance.pk, is_active=True).exists()
        cupo = self.sucursal.cupo_usuarios()
        if datos.get('is_active') and not estaba_activo and cupo == 0:
            raise forms.ValidationError(
                f'Puedes tener como máximo {self.sucursal.plan.max_usuarios} usuario(s) activo(s). '
                'Desactiva otro usuario o comunícate con el proveedor del sistema.')
        if datos.get('password'):
            try:
                validate_password(datos['password'], self.instance)
            except forms.ValidationError as e:
                self.add_error('password', e)
        return datos

    def save(self, commit=True):
        u = super().save(commit=False)
        rol = self.cleaned_data['rol']
        u.is_staff = False  # is_staff/superusuario: solo el dueño del SaaS
        if self.cleaned_data['password']:
            u.set_password(self.cleaned_data['password'])
        u.save()
        u.groups.set(Group.objects.filter(name=rol))
        perfil, _ = Perfil.objects.get_or_create(usuario=u, defaults={'empresa': self.sucursal.empresa})
        perfil.sucursales.add(self.sucursal)
        return u
