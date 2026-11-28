from django import forms

from ..models import Configuracion
from .comun import Estilo


class ConfiguracionForm(Estilo, forms.ModelForm):
    class Meta:
        model = Configuracion
        fields = ['nombre', 'logo', 'moneda', 'color_principal', 'color_lateral', 'ciudad', 'direccion', 'telefono',
                  'nit', 'mensaje_recibo', 'modo_cocina', 'codigo_pais', 'cocina_alerta', 'cocina_demora']
        widgets = {'logo': forms.FileInput(attrs={'accept': 'image/*'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in ['color_principal', 'color_lateral']:
            self.fields[campo].widget.input_type = 'color'
            self.fields[campo].widget.attrs['class'] = 'form-control form-control-color w-100'

    def clean(self):
        datos = super().clean()
        if datos.get('cocina_alerta') and datos.get('cocina_demora') and datos['cocina_alerta'] >= datos['cocina_demora']:
            self.add_error('cocina_demora', 'Debe ser mayor que los minutos de la alerta naranja.')
        return datos
