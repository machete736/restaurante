from django import forms

from ..models import CuentaCorreo
from .comun import Estilo


class CuentaCorreoForm(Estilo, forms.ModelForm):
    clave = forms.CharField(
        label='Contraseña de aplicación de Gmail', required=False, strip=True,
        widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'new-password'}),
        help_text='Son 16 letras que da Google en "Contraseñas de aplicaciones" (no es la contraseña normal del correo).')

    class Meta:
        model = CuentaCorreo
        fields = ['activo', 'correo', 'remitentes', 'exigir_firma', 'minutos_espera', 'qr_imagen', 'servidor']
        widgets = {'qr_imagen': forms.FileInput(attrs={'accept': 'image/*'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.clave_cifrada:
            self.fields['clave'].help_text = 'Ya está guardada (cifrada). Déjala vacía para no cambiarla.'

    def clean_clave(self):
        clave = self.cleaned_data['clave'].replace(' ', '')
        if clave and not clave.isalnum():
            raise forms.ValidationError('La contraseña de aplicación solo tiene letras (16).')
        return clave

    def clean(self):
        datos = super().clean()
        if datos.get('activo') and not (datos.get('correo') and datos.get('remitentes') and (datos.get('clave') or self.instance.clave_cifrada)):
            raise forms.ValidationError('Para activar la verificación automática completa el correo, la contraseña de aplicación y los remitentes del banco.')
        return datos

    def save(self, commit=True):
        cuenta = super().save(commit=False)
        if self.cleaned_data.get('clave'):
            cuenta.guardar_clave(self.cleaned_data['clave'])
        if commit:
            cuenta.save()
        return cuenta
