from django import forms
from django.utils import timezone

from ..models import Mesa, Reserva
from .comun import Estilo


class ReservaForm(Estilo, forms.ModelForm):
    class Meta:
        model = Reserva
        fields = ['cliente', 'telefono', 'fecha', 'hora', 'personas', 'mesa', 'notas', 'estado']
        labels = {'cliente': 'Nombre', 'telefono': 'Teléfono / WhatsApp', 'personas': 'Personas', 'mesa': 'Mesa (opcional)'}
        widgets = {
            'fecha': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'hora': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['mesa'].queryset = Mesa.objects.filter(activa=True)
        self.fields['mesa'].empty_label = '— Asignar después —'
        if not self.instance.pk:
            self.fields['fecha'].initial = timezone.localdate()

    def clean(self):
        datos = super().clean()
        mesa, fecha, hora = datos.get('mesa'), datos.get('fecha'), datos.get('hora')
        if mesa and fecha and hora and mesa.capacidad < (datos.get('personas') or 0):
            self.add_error('mesa', f'La {mesa} es para {mesa.capacidad} personas.')
        if mesa and fecha and hora:
            # Otra reserva activa en la misma mesa a menos de 2 horas.
            choque = Reserva.objects.filter(mesa=mesa, fecha=fecha, estado__in=Reserva.ACTIVAS).exclude(pk=self.instance.pk)
            for r in choque:
                minutos = abs((r.hora.hour * 60 + r.hora.minute) - (hora.hour * 60 + hora.minute))
                if minutos < 120:
                    self.add_error('mesa', f'La {mesa} ya está reservada a las {r.hora:%H:%M} ({r.cliente}).')
                    break
        return datos
