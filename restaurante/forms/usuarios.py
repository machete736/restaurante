from django import forms
from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password

from ..models import solo_letras
from .comun import Estilo

ROLES = [('Mesero', 'Mesero'), ('Cocina', 'Cocina'), ('Caja', 'Caja'), ('Administrador', 'Administrador')]


class UsuarioForm(Estilo, forms.ModelForm):
    rol = forms.ChoiceField(choices=ROLES)
    password = forms.CharField(label='Contraseña', required=False, widget=forms.PasswordInput(render_value=False))

    class Meta:
        model = User
        fields = ['username', 'first_name', 'last_name', 'is_active']
        labels = {'username': 'Usuario', 'first_name': 'Nombre', 'last_name': 'Apellido', 'is_active': 'Activo'}

    def __init__(self, *args, editor, **kwargs):
        super().__init__(*args, **kwargs)
        self.editor = editor
        for campo in ['first_name', 'last_name']:
            self.fields[campo].required = True
            self.fields[campo].validators.append(solo_letras)
        nuevo = self.instance.pk is None
        self.fields['password'].required = nuevo
        if not nuevo:
            self.fields['password'].help_text = 'Déjala vacía para no cambiarla.'
            u = self.instance
            self.initial['rol'] = 'Administrador' if u.is_staff else (u.groups.values_list('name', flat=True).first() or 'Mesero')

    def clean(self):
        datos = super().clean()
        if self.instance.pk == self.editor.pk and (datos.get('rol') != 'Administrador' or not datos.get('is_active')):
            raise forms.ValidationError('No puedes quitarte el rol de administrador ni desactivarte a ti mismo.')
        if datos.get('password'):
            try:
                validate_password(datos['password'], self.instance)
            except forms.ValidationError as e:
                self.add_error('password', e)
        return datos

    def save(self, commit=True):
        u = super().save(commit=False)
        rol = self.cleaned_data['rol']
        u.is_staff = rol == 'Administrador'
        if self.cleaned_data['password']:
            u.set_password(self.cleaned_data['password'])
        u.save()
        u.groups.set([] if u.is_staff else Group.objects.filter(name=rol))
        return u
