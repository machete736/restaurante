from django import forms

from ..models import DatosFacturacion, Factura
from .comun import Estilo


class DatosFacturacionForm(Estilo, forms.ModelForm):
    token = forms.CharField(label='Token delegado del SIN', required=False, widget=forms.PasswordInput(render_value=False),
                            help_text='Lo genera el dueño del NIT en SIAT en línea → "Token Delegado Piloto" (o de producción).')

    class Meta:
        model = DatosFacturacion
        fields = ['activo', 'practica', 'ambiente', 'nit', 'razon_social', 'municipio', 'telefono', 'direccion', 'codigo_sistema',
                  'codigo_sucursal', 'codigo_punto_venta', 'actividad_economica', 'codigo_producto_sin', 'unidad_medida',
                  'url_servicios', 'url_qr']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.token_cifrado:
            self.fields['token'].help_text = 'Ya está guardado (cifrado). Déjalo vacío para no cambiarlo.'
        self.fields['nit'].widget.attrs.update({'inputmode': 'numeric', 'data-solo': 'numeros'})

    def clean_nit(self):
        nit = self.cleaned_data['nit'].strip()
        if nit and not nit.isdigit():
            raise forms.ValidationError('El NIT solo lleva números.')
        return nit

    def clean(self):
        datos = super().clean()
        if datos.get('activo'):
            faltan = [self.fields[c].label for c in ('nit', 'razon_social', 'actividad_economica', 'codigo_producto_sin') if not datos.get(c)]
            if not datos.get('practica'):
                if not datos.get('codigo_sistema'):
                    faltan.append('Código de sistema')
                if not (datos.get('token') or self.instance.token_cifrado):
                    faltan.append('Token delegado')
            if faltan:
                raise forms.ValidationError('Para facturar completa: ' + ', '.join(faltan) + '.')
        return datos

    def save(self, commit=True):
        d = super().save(commit=False)
        if self.cleaned_data.get('token'):
            d.guardar_token(self.cleaned_data['token'])
            d.cuis = ''  # con otro token/NIT se vuelve a pedir el CUIS
        if commit:
            d.save()
        return d


class ClienteFacturaForm(Estilo, forms.Form):
    """Datos del cliente al cobrar (prefijo 'fac'). Sin datos: 'S/N' con documento 0."""

    quiere = forms.BooleanField(label='Emitir factura', required=False)
    tipo_documento = forms.TypedChoiceField(label='Documento', choices=Factura.Documento.choices, coerce=int, required=False,
                                            empty_value=Factura.Documento.CI, initial=Factura.Documento.CI)
    numero_documento = forms.CharField(label='N° de documento', max_length=20, required=False)
    complemento = forms.CharField(label='Compl.', max_length=5, required=False)
    razon_social = forms.CharField(label='Nombre o razón social', max_length=200, required=False)

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('prefix', 'fac')
        super().__init__(*args, **kwargs)
        self.fields['numero_documento'].widget.attrs.update({'inputmode': 'numeric', 'autocomplete': 'off'})

    def clean(self):
        datos = super().clean()
        numero = (datos.get('numero_documento') or '').strip()
        if datos.get('quiere') and numero and not numero.isdigit() and datos.get('tipo_documento') in (Factura.Documento.CI, Factura.Documento.NIT):
            self.add_error('numero_documento', 'El CI o NIT solo lleva números.')
        if datos.get('quiere') and numero and not (datos.get('razon_social') or '').strip():
            self.add_error('razon_social', 'Escribe el nombre o razón social que irá en la factura.')
        return datos

    def cliente(self):
        """Datos para emitir, o None si no pidió factura."""
        d = self.cleaned_data
        if not d.get('quiere'):
            return None
        return {'razon_social': d['razon_social'].strip().upper() or 'S/N', 'tipo_documento': d['tipo_documento'],
                'numero_documento': d['numero_documento'].strip() or '0', 'complemento': d['complemento'].strip().upper()}


class AnularFacturaForm(Estilo, forms.Form):
    motivo = forms.ChoiceField(label='Motivo', choices=[])
    detalle = forms.CharField(max_length=200, required=False)

    def __init__(self, *args, motivos, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['motivo'].choices = motivos
