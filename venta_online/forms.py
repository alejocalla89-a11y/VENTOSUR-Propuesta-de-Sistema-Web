"""
Formularios públicos de venta online.
"""

from django import forms
from django.utils import timezone

from flota.models import Agencia

CLASE_CONTROL = 'form-control'
CLASE_SELECT = 'form-select'


class BusquedaSalidaForm(forms.Form):
    """Búsqueda de salidas por origen, destino y fecha."""

    origen = forms.ModelChoiceField(
        queryset=Agencia.objects.filter(activo=True).order_by('ciudad', 'nombre'),
        required=False,
        empty_label='Todos los orígenes',
        label='Origen',
        widget=forms.Select(attrs={'class': CLASE_SELECT}),
    )
    destino = forms.ModelChoiceField(
        queryset=Agencia.objects.filter(activo=True).order_by('ciudad', 'nombre'),
        required=False,
        empty_label='Todos los destinos',
        label='Destino',
        widget=forms.Select(attrs={'class': CLASE_SELECT}),
    )
    fecha = forms.DateField(
        required=False,
        label='Fecha de viaje',
        widget=forms.DateInput(attrs={'type': 'date', 'class': CLASE_CONTROL}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        hoy = timezone.localdate()
        self.fields['fecha'].widget.attrs.setdefault('min', hoy.isoformat())

    def clean(self):
        cleaned = super().clean()
        origen = cleaned.get('origen')
        destino = cleaned.get('destino')
        fecha = cleaned.get('fecha')

        if origen and destino and origen.pk == destino.pk:
            self.add_error('destino', 'El origen y el destino deben ser diferentes.')
        if fecha and fecha < timezone.localdate():
            self.add_error('fecha', 'La fecha de viaje no puede ser anterior a hoy.')
        return cleaned


class DatosPasajeroForm(forms.Form):
    """Datos del pasajero para registrar una reserva web."""

    pasajero_nombre = forms.CharField(
        label='Nombres y apellidos',
        min_length=3,
        max_length=150,
        widget=forms.TextInput(
            attrs={
                'class': CLASE_CONTROL,
                'placeholder': 'Ej: María Quispe Mamani',
                'autocomplete': 'name',
                'autofocus': True,
            }
        ),
    )
    pasajero_dni = forms.RegexField(
        regex=r'^\d{8}$',
        label='DNI',
        max_length=8,
        error_messages={'invalid': 'Ingresa un DNI válido de 8 dígitos numéricos.'},
        widget=forms.TextInput(
            attrs={
                'class': CLASE_CONTROL,
                'placeholder': '8 dígitos',
                'maxlength': '8',
                'inputmode': 'numeric',
                'autocomplete': 'off',
            }
        ),
    )
    pasajero_telefono = forms.RegexField(
        regex=r'^[0-9+\-\s]{6,15}$',
        label='Teléfono',
        required=False,
        error_messages={'invalid': 'Ingresa un teléfono válido (6 a 15 dígitos).'},
        widget=forms.TextInput(
            attrs={
                'class': CLASE_CONTROL,
                'placeholder': 'Ej: 999 888 777',
                'autocomplete': 'tel',
            }
        ),
    )
    pasajero_email = forms.EmailField(
        label='Correo electrónico (opcional)',
        required=False,
        max_length=254,
        widget=forms.EmailInput(
            attrs={
                'class': CLASE_CONTROL,
                'placeholder': 'tucorreo@ejemplo.com',
                'autocomplete': 'email',
            }
        ),
    )
    acepta_terminos = forms.BooleanField(
        label='Acepto las condiciones de la reserva',
        required=True,
        error_messages={'required': 'Debes aceptar las condiciones de la reserva para continuar.'},
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )
    # Honeypot antispam: los humanos no lo ven ni lo completan.
    website = forms.CharField(
        required=False,
        widget=forms.TextInput(
            attrs={
                'class': 'd-none',
                'autocomplete': 'off',
                'tabindex': '-1',
                'aria-hidden': 'true',
            }
        ),
    )

    def clean_website(self):
        if self.cleaned_data.get('website'):
            raise forms.ValidationError('Solicitud inválida.')
        return ''

    def clean_pasajero_nombre(self):
        nombre = ' '.join(self.cleaned_data['pasajero_nombre'].split())
        if len(nombre) < 3:
            raise forms.ValidationError('Ingresa el nombre completo del pasajero.')
        return nombre

    def clean_pasajero_telefono(self):
        return ' '.join(self.cleaned_data.get('pasajero_telefono', '').split())


class ConsultaReservaForm(forms.Form):
    """Consulta de una reserva por código público."""

    codigo = forms.CharField(
        label='Código de reserva',
        max_length=20,
        widget=forms.TextInput(
            attrs={
                'class': CLASE_CONTROL,
                'placeholder': 'Ej: VS-AB12CD34',
                'autocomplete': 'off',
                'style': 'text-transform: uppercase;',
            }
        ),
    )

    def clean_codigo(self):
        codigo = self.cleaned_data['codigo'].strip().upper()
        if not codigo.startswith('VS-') or len(codigo) != 11:
            raise forms.ValidationError('El código debe tener el formato VS-XXXXXXXX.')
        return codigo
