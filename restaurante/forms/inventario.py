from decimal import Decimal

from django import forms

from ..models import Insumo, Movimiento, RecetaLinea
from .comun import Estilo

Tipo = Movimiento.Tipo


class InsumoForm(Estilo, forms.ModelForm):
    minimo = forms.DecimalField(label='Stock mínimo en esta sucursal (alerta)', min_value=0, max_digits=12, decimal_places=3,
                                required=False, initial=0)

    class Meta:
        model = Insumo
        fields = ['nombre', 'unidad', 'costo', 'activo']

    def clean_nombre(self):
        nombre = self.cleaned_data['nombre'].strip()
        if Insumo.objects.filter(nombre__iexact=nombre).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Ya existe un insumo con ese nombre.')
        return nombre


class MovimientoForm(Estilo, forms.Form):
    """Compra (entra), merma (sale) o ajuste por conteo (queda en lo contado)."""

    tipo = forms.ChoiceField(choices=[(Tipo.COMPRA, 'Compra / entrada'), (Tipo.MERMA, 'Merma / pérdida'), (Tipo.AJUSTE, 'Conteo físico (ajuste)')])
    insumo = forms.ModelChoiceField(Insumo.objects.filter(activo=True), empty_label='Elige un insumo')
    cantidad = forms.DecimalField(min_value=0, max_digits=12, decimal_places=3,
                                  help_text='Compra o merma: cuánto entra o sale. Conteo: cuánto hay realmente.')
    costo_unitario = forms.DecimalField(label='Costo por unidad (compra)', required=False, min_value=0, max_digits=10, decimal_places=2)
    nota = forms.CharField(max_length=150, required=False, widget=forms.TextInput(attrs={'placeholder': 'Proveedor, N° de factura, motivo...'}))

    def clean(self):
        datos = super().clean()
        if datos.get('tipo') in (Tipo.COMPRA, Tipo.MERMA) and datos.get('cantidad') is not None and datos['cantidad'] <= Decimal('0'):
            self.add_error('cantidad', 'Debe ser mayor a 0.')
        if datos.get('tipo') != Tipo.COMPRA:
            datos['costo_unitario'] = None
        return datos


class RecetaLineaForm(Estilo, forms.ModelForm):
    class Meta:
        model = RecetaLinea
        fields = ['insumo', 'cantidad']

    def __init__(self, *args, plato, **kwargs):
        super().__init__(*args, **kwargs)
        self.plato = plato
        self.fields['insumo'].queryset = Insumo.objects.filter(activo=True)
        self.fields['insumo'].empty_label = 'Elige un insumo'
        self.fields['insumo'].label_from_instance = lambda i: f'{i.nombre} ({i.unidad})'

    def clean_insumo(self):
        insumo = self.cleaned_data['insumo']
        if RecetaLinea.objects.filter(plato=self.plato, insumo=insumo).exists():
            raise forms.ValidationError('Ese insumo ya está en la receta; quítalo y vuelve a agregarlo para cambiar la cantidad.')
        return insumo

    def save(self, commit=True):
        linea = super().save(commit=False)
        linea.plato = self.plato
        if commit:
            linea.save()
        return linea
