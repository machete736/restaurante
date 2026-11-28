from datetime import timedelta

from django import forms
from django.contrib.auth.models import User
from django.core.validators import MinValueValidator
from django.utils import timezone

from .. import tenant
from ..models import Egreso, MetodoPago, Turno
from .comun import Estilo


class CobrarForm(Estilo, forms.Form):
    metodo_pago = forms.ChoiceField(choices=MetodoPago.choices, initial=MetodoPago.EFECTIVO)
    monto_recibido = forms.DecimalField(required=False, min_value=0, max_digits=8, decimal_places=2)
    costo_envio = forms.DecimalField(required=False, min_value=0, max_digits=8, decimal_places=2)
    liberar = forms.BooleanField(required=False, initial=True, label='Liberar la mesa (los clientes se van)')

    def __init__(self, *args, platos, es_delivery, **kwargs):
        super().__init__(*args, **kwargs)
        self.platos = platos
        self.es_delivery = es_delivery

    def clean(self):
        datos = super().clean()
        # El envío solo existe en delivery; en otros tipos se ignora lo que llegue.
        datos['costo_envio'] = (datos.get('costo_envio') or 0) if self.es_delivery else 0
        datos['total'] = total = self.platos + datos['costo_envio']
        if datos.get('metodo_pago') != MetodoPago.EFECTIVO:
            datos['monto_recibido'] = None
        elif datos.get('monto_recibido') is not None and datos['monto_recibido'] < total:
            self.add_error('monto_recibido', f'Lo recibido es menor al total ({total:.2f}).')
        return datos


class AbrirTurnoForm(Estilo, forms.ModelForm):
    class Meta:
        model = Turno
        fields = ['monto_inicial']
        labels = {'monto_inicial': 'Efectivo inicial en caja'}


class CerrarTurnoForm(Estilo, forms.ModelForm):
    class Meta:
        model = Turno
        fields = ['monto_contado', 'notas']
        labels = {'monto_contado': 'Efectivo contado en caja', 'notas': 'Observaciones'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['monto_contado'].required = True
        self.fields['monto_contado'].validators.append(MinValueValidator(0))


class EgresoForm(Estilo, forms.ModelForm):
    class Meta:
        model = Egreso
        fields = ['fecha', 'categoria', 'monto', 'metodo', 'empleado', 'proveedor', 'comprobante', 'descripcion', 'foto']
        labels = {'categoria': 'Tipo de egreso', 'descripcion': 'Detalle'}
        widgets = {
            'fecha': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'foto': forms.FileInput(attrs={'accept': 'image/*'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['empleado'].queryset = User.objects.filter(is_active=True, perfil__sucursales=tenant.actual()).distinct().order_by('first_name', 'username')
        self.fields['empleado'].label_from_instance = lambda u: u.get_full_name() or u.username
        self.fields['empleado'].empty_label = '— Elegir empleado —'
        self.fields['descripcion'].widget.attrs['placeholder'] = 'Ej.: sueldo semana 2, 3 garrafas, verduras del mercado...'
        self.fields['proveedor'].widget.attrs['placeholder'] = 'Ej.: Mercado Rodríguez, Distribuidora...'
        self.fields['fecha'].required = False
        self.fields['fecha'].initial = timezone.localdate()

    def clean_fecha(self):
        return self.cleaned_data.get('fecha') or timezone.localdate()

    def clean(self):
        datos = super().clean()
        if datos.get('categoria') in Egreso.CON_EMPLEADO:
            if not datos.get('empleado'):
                self.add_error('empleado', 'Indica a qué empleado se le paga.')
        else:
            datos['empleado'] = None
        return datos


class FiltroFechasForm(forms.Form):
    """Periodo para egresos y reportes. Por defecto, el mes en curso."""

    PERIODOS = [('hoy', 'Hoy'), ('ayer', 'Ayer'), ('7', 'Últimos 7 días'), ('mes', 'Este mes'),
                ('mes_pasado', 'Mes pasado'), ('rango', 'Elegir fechas')]
    periodo = forms.ChoiceField(choices=PERIODOS, required=False)
    desde = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}))
    hasta = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}))

    def rango(self):
        """(desde, hasta) inclusivos según el periodo elegido."""
        hoy = timezone.localdate()
        datos = self.cleaned_data if self.is_valid() else {}
        periodo = datos.get('periodo') or 'mes'
        if periodo == 'hoy':
            return hoy, hoy
        if periodo == 'ayer':
            return hoy - timedelta(days=1), hoy - timedelta(days=1)
        if periodo == '7':
            return hoy - timedelta(days=6), hoy
        if periodo == 'mes_pasado':
            fin = hoy.replace(day=1) - timedelta(days=1)
            return fin.replace(day=1), fin
        if periodo == 'rango' and datos.get('desde') and datos.get('hasta'):
            return min(datos['desde'], datos['hasta']), max(datos['desde'], datos['hasta'])
        return hoy.replace(day=1), hoy
