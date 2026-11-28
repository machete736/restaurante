from django import forms

from ..models import Categoria, Plato
from .comun import Estilo


class PlatoForm(Estilo, forms.ModelForm):
    class Meta:
        model = Plato
        fields = ['nombre', 'categoria', 'precio', 'descripcion', 'imagen', 'disponible', 'codigo_producto_sin']
        labels = {'categoria': 'Categoría', 'descripcion': 'Descripción', 'imagen': 'Foto'}
        widgets = {'imagen': forms.FileInput(attrs={'accept': 'image/*'})}


class CategoriaForm(Estilo, forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ['nombre', 'orden']

    def clean_nombre(self):
        nombre = self.cleaned_data['nombre']
        if Categoria.objects.filter(nombre__iexact=nombre).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Ya existe una categoría con ese nombre.')
        return nombre
