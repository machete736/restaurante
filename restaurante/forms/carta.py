from django import forms

from ..models import Categoria, Plato
from .comun import Estilo


class PlatoForm(Estilo, forms.ModelForm):
    class Meta:
        model = Plato
        fields = ['nombre', 'categoria', 'precio', 'descripcion', 'imagen', 'disponible']
        labels = {'categoria': 'Categoría', 'descripcion': 'Descripción', 'imagen': 'Foto'}
        widgets = {'imagen': forms.FileInput(attrs={'accept': 'image/*'})}


class CategoriaForm(Estilo, forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ['nombre', 'orden']
