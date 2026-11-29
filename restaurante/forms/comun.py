from django import forms

from ..tenant import PorSucursal

SIN_NOMBRE = 'Sin nombre'

# Qué caracteres acepta cada campo mientras se escribe (base.html filtra según data-solo).
# El servidor valida igual con los validadores del modelo/formulario.
SOLO = {
    'telefono': 'telefono',
    'first_name': 'letras', 'last_name': 'letras', 'cliente': 'letras',
    'numero': 'numeros', 'capacidad': 'numeros', 'orden': 'numeros', 'cantidad': 'numeros',
}


class Estilo:
    """Clases de Bootstrap y filtros de teclado para cualquier formulario."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nombre, campo in self.fields.items():
            qs = getattr(campo, 'queryset', None)
            if qs is not None and isinstance(qs.model._default_manager, PorSucursal):
                campo.queryset = qs & qs.model._default_manager.all()
            w = campo.widget
            if isinstance(campo, forms.DecimalField):
                campo.localize = True  # acepta "0,5" además de "0.5" (en Bolivia se escribe con coma)
                campo.widget = w = forms.TextInput()
                w.attrs.update({'inputmode': 'decimal', 'data-solo': 'decimal', 'autocomplete': 'off',
                                'data-decimales': campo.decimal_places if campo.decimal_places is not None else 2})
            elif isinstance(campo, forms.IntegerField):
                campo.widget = w = forms.TextInput()
                w.attrs.update({'inputmode': 'numeric', 'data-solo': 'numeros', 'autocomplete': 'off'})
            if nombre in SOLO and not isinstance(campo, forms.DecimalField):
                w.attrs['data-solo'] = SOLO[nombre]
                if SOLO[nombre] == 'telefono':
                    w.input_type = 'tel'
                    w.attrs['inputmode'] = 'tel'
            if isinstance(w, forms.CheckboxInput):
                w.attrs['class'] = 'form-check-input'
            elif isinstance(w, forms.Select):
                w.attrs['class'] = 'form-select'
            else:
                w.attrs['class'] = 'form-control'
            if isinstance(w, forms.Textarea):
                w.attrs['rows'] = 3
