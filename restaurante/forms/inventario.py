from decimal import Decimal

from django import forms

from ..models import Categoria, Insumo, Movimiento, Plato, Proveedor, RecetaLinea
from .comun import Estilo

Tipo = Movimiento.Tipo


class InsumoForm(Estilo, forms.ModelForm):
    minimo = forms.DecimalField(label='Stock mínimo en esta sucursal (alerta)', min_value=0, max_digits=12, decimal_places=3,
                                required=False, initial=0)
    # Reventa: con qué producto de la carta se vende (uno que ya existe, o se crea con este precio y categoría).
    plato_existente = forms.ModelChoiceField(Plato.objects.all(), required=False, label='Producto de la carta',
                                             empty_label='Crear uno nuevo con este nombre')
    precio_venta = forms.DecimalField(label='Precio de venta', min_value=0, max_digits=8, decimal_places=2, required=False)
    categoria_carta = forms.ModelChoiceField(Categoria.objects.all(), required=False, label='Categoría en la carta',
                                             empty_label='Elige la categoría')

    class Meta:
        model = Insumo
        fields = ['nombre', 'tipo', 'unidad', 'costo', 'proveedor', 'activo']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['tipo'].required = False  # vacío = ingrediente
        self.fields['proveedor'].queryset = Proveedor.objects.filter(activo=True)
        self.fields['proveedor'].empty_label = 'Sin proveedor fijo'
        plato = self.instance.plato_venta if self.instance.pk else None
        if plato:
            self.initial.update({'plato_existente': plato.pk, 'precio_venta': plato.precio, 'categoria_carta': plato.categoria_id})

    def clean_tipo(self):
        return self.cleaned_data.get('tipo') or Insumo.Tipo.INGREDIENTE

    def clean(self):
        datos = super().clean()
        if datos.get('tipo') == Insumo.Tipo.REVENTA:
            if datos.get('precio_venta') is None:
                self.add_error('precio_venta', 'Pon el precio al que se vende.')
            if not datos.get('plato_existente') and not datos.get('categoria_carta'):
                self.add_error('categoria_carta', 'Elige en qué categoría de la carta aparece.')
            otro = datos.get('plato_existente') and Insumo.objects.filter(plato_venta=datos['plato_existente']).exclude(pk=self.instance.pk).first()
            if otro:
                self.add_error('plato_existente', f'Ese producto ya se vende con el insumo {otro.nombre}.')
        return datos

    def guardar_venta(self, insumo):
        """Reventa: crea o actualiza el producto de la carta (precio, categoría) y su receta de 1 unidad."""
        d = self.cleaned_data
        if insumo.tipo != Insumo.Tipo.REVENTA:
            return None
        plato = d.get('plato_existente') or insumo.plato_venta or Plato(nombre=insumo.nombre)
        plato.precio = d['precio_venta']
        if d.get('categoria_carta'):
            plato.categoria = d['categoria_carta']
        plato.save()
        RecetaLinea.objects.get_or_create(plato=plato, insumo=insumo, defaults={'cantidad': Decimal('1')})
        if insumo.plato_venta_id != plato.pk:
            insumo.plato_venta = plato
            insumo.save(update_fields=['plato_venta'])
        return plato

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
        fields = ['insumo', 'cantidad', 'solo_llevar']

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


class ProveedorForm(Estilo, forms.ModelForm):
    class Meta:
        model = Proveedor
        fields = ['nombre', 'rubro', 'telefono', 'contacto', 'nit', 'notas', 'activo']

    def clean_nombre(self):
        nombre = self.cleaned_data['nombre'].strip()
        if Proveedor.objects.filter(nombre__iexact=nombre).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Ya hay un proveedor con ese nombre.')
        return nombre
