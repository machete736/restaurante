from django import forms
from django.core.validators import MaxValueValidator

from ..models import Pedido, PedidoItem, Plato
from .comun import SIN_NOMBRE, Estilo


class AgregarItemForm(Estilo, forms.ModelForm):
    class Meta:
        model = PedidoItem
        fields = ['plato', 'cantidad', 'nota', 'para_llevar']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['plato'].queryset = Plato.objects.filter(disponible=True)
        self.fields['cantidad'].validators.append(MaxValueValidator(99))


class NuevoPedidoForm(Estilo, forms.ModelForm):
    """Pedido sin mesa: para llevar o delivery."""

    tipo = forms.ChoiceField(choices=[(Pedido.Tipo.LLEVAR, 'Para llevar'), (Pedido.Tipo.DELIVERY, 'Delivery')])

    class Meta:
        model = Pedido
        fields = ['tipo', 'cliente', 'telefono', 'hora_entrega', 'direccion', 'ubicacion', 'notas']
        labels = {'cliente': 'Nombre del cliente', 'telefono': 'Teléfono / WhatsApp', 'direccion': 'Dirección',
                  'notas': 'Referencia / notas', 'hora_entrega': '¿Para qué hora? (opcional)'}
        widgets = {
            'cliente': forms.TextInput(attrs={'placeholder': SIN_NOMBRE}),
            'hora_entrega': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
            'ubicacion': forms.Textarea(attrs={'rows': 2, 'placeholder': 'Pega aquí la ubicación que mandó por WhatsApp (enlace de Google Maps o coordenadas)'}),
        }

    def clean_cliente(self):
        return self.cleaned_data['cliente'].strip() or SIN_NOMBRE

    def clean(self):
        datos = super().clean()
        if datos.get('tipo') == Pedido.Tipo.DELIVERY:
            if not datos.get('telefono'):
                self.add_error('telefono', 'Obligatorio para delivery.')
            if not datos.get('direccion') and not datos.get('ubicacion'):
                self.add_error('direccion', 'Escribe la dirección o pega la ubicación del cliente.')
            elif not datos.get('direccion'):
                datos['direccion'] = 'Ver ubicación enviada'  # la BD exige dirección en delivery
        return datos
