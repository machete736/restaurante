from django import forms

from ..models import Mesa
from .comun import Estilo


class MesaForm(Estilo, forms.ModelForm):
    class Meta:
        model = Mesa
        fields = ['numero', 'capacidad', 'activa']
        labels = {'numero': 'Número de mesa', 'capacidad': 'Sillas'}
