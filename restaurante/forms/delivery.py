from django import forms

from ..models import Repartidor
from .comun import Estilo


class RepartidorForm(Estilo, forms.ModelForm):
    class Meta:
        model = Repartidor
        fields = ['nombre', 'telefono', 'externo', 'activo']

    def clean_nombre(self):
        nombre = self.cleaned_data['nombre'].strip()
        if Repartidor.objects.filter(nombre__iexact=nombre).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Ya hay un repartidor con ese nombre.')
        return nombre
