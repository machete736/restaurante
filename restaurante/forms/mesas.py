from django import forms

from ..models import Mesa
from .comun import Estilo


class MesaForm(Estilo, forms.ModelForm):
    class Meta:
        model = Mesa
        fields = ['numero', 'capacidad', 'activa']
        labels = {'numero': 'Número de mesa', 'capacidad': 'Sillas'}

    def clean_numero(self):
        # La BD exige número único por sucursal; el form no ve el campo sucursal, así que se valida aquí.
        n = self.cleaned_data['numero']
        if Mesa.objects.filter(numero=n).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Ya existe una mesa con ese número.')
        return n
