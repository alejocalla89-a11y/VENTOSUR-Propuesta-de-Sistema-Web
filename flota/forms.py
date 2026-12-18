"""
Forms para la app Flota.
"""

from django import forms
from django.core.exceptions import ValidationError

from .models import Agencia, Bus, Conductor, Ruta, Salida


class AgenciaForm(forms.ModelForm):
    class Meta:
        model = Agencia
        fields = ['nombre', 'ciudad', 'direccion', 'telefono', 'activo']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Terminal Central Juliaca'}),
            'ciudad': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Juliaca'}),
            'direccion': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Av. Circunvalación 450'}),
            'telefono': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '051-321001'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean_nombre(self):
        nombre = self.cleaned_data['nombre'].strip()
        if len(nombre) < 3:
            raise ValidationError('El nombre debe tener al menos 3 caracteres.')
        return nombre


class RutaForm(forms.ModelForm):
    class Meta:
        model = Ruta
        fields = [
            'origen',
            'destino',
            'precio_pasaje',
            'tarifa_base_encomienda',
            'tarifa_kg_encomienda',
            'duracion_horas',
            'activo',
        ]
        widgets = {
            'origen': forms.Select(attrs={'class': 'form-select'}),
            'destino': forms.Select(attrs={'class': 'form-select'}),
            'precio_pasaje': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01'}),
            'tarifa_base_encomienda': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
            'tarifa_kg_encomienda': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
            'duracion_horas': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.1', 'min': '0.1'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Solo agencias activas en los selects
        self.fields['origen'].queryset = Agencia.objects.filter(activo=True).order_by('ciudad', 'nombre')
        self.fields['destino'].queryset = Agencia.objects.filter(activo=True).order_by('ciudad', 'nombre')

    def clean(self):
        cleaned_data = super().clean()
        origen = cleaned_data.get('origen')
        destino = cleaned_data.get('destino')

        if origen and destino and origen == destino:
            raise ValidationError('La agencia de origen y destino no pueden ser la misma.')

        # Verificar duplicado (excluyendo instancia actual si es edición)
        if origen and destino:
            qs = Ruta.objects.filter(origen=origen, destino=destino)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise ValidationError('Ya existe una ruta entre estas dos agencias.')

        return cleaned_data


class BusForm(forms.ModelForm):
    class Meta:
        model = Bus
        fields = ['placa', 'modelo', 'filas', 'columnas', 'activo']
        widgets = {
            'placa': forms.TextInput(
                attrs={'class': 'form-control', 'placeholder': 'Z1A-901', 'style': 'text-transform: uppercase;'}
            ),
            'modelo': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Marcopolo G7'}),
            'filas': forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'max': '20'}),
            'columnas': forms.NumberInput(attrs={'class': 'form-control', 'min': '2', 'max': '6'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean_placa(self):
        placa = self.cleaned_data['placa'].strip().upper()
        # Validar formato placa peruana (opcional)
        return placa

    def clean_filas(self):
        filas = self.cleaned_data['filas']
        if filas < 1 or filas > 20:
            raise ValidationError('Las filas deben estar entre 1 y 20.')
        return filas

    def clean_columnas(self):
        columnas = self.cleaned_data['columnas']
        if columnas < 2 or columnas > 6:
            raise ValidationError('Las columnas deben estar entre 2 y 6.')
        if columnas % 2 != 0:
            raise ValidationError('Las columnas deben ser número par (ej: 4 para 2+2 con pasillo).')
        return columnas


class ConductorForm(forms.ModelForm):
    class Meta:
        model = Conductor
        fields = ['dni', 'nombres', 'licencia', 'telefono', 'activo']
        widgets = {
            'dni': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '40112233', 'maxlength': '8'}),
            'nombres': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Jorge Paredes'}),
            'licencia': forms.TextInput(
                attrs={'class': 'form-control', 'placeholder': 'Q40112233', 'style': 'text-transform: uppercase;'}
            ),
            'telefono': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '951111111'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean_dni(self):
        dni = self.cleaned_data['dni'].strip()
        if not dni.isdigit() or len(dni) != 8:
            raise ValidationError('El DNI debe tener 8 dígitos numéricos.')
        return dni

    def clean_licencia(self):
        licencia = self.cleaned_data['licencia'].strip().upper()
        return licencia


class SalidaForm(forms.ModelForm):
    class Meta:
        model = Salida
        fields = ['ruta', 'bus', 'conductor', 'fecha_hora_salida', 'estado', 'activo']
        widgets = {
            'ruta': forms.Select(attrs={'class': 'form-select'}),
            'bus': forms.Select(attrs={'class': 'form-select'}),
            'conductor': forms.Select(attrs={'class': 'form-select'}),
            'fecha_hora_salida': forms.DateTimeInput(
                attrs={
                    'class': 'form-control',
                    'type': 'datetime-local',
                }
            ),
            'estado': forms.Select(attrs={'class': 'form-select'}),
            'activo': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Solo items activos en selects
        self.fields['ruta'].queryset = Ruta.objects.filter(activo=True).select_related('origen', 'destino')
        self.fields['bus'].queryset = Bus.objects.filter(activo=True)
        self.fields['conductor'].queryset = Conductor.objects.filter(activo=True)

        # Establecer valor por defecto para fecha_hora_salida (mañana a las 8am)
        if not self.instance.pk:
            from datetime import timedelta

            from django.utils import timezone

            manana = (timezone.now() + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
            self.fields['fecha_hora_salida'].initial = manana.strftime('%Y-%m-%dT%H:%M')

    def clean_fecha_hora_salida(self):
        fecha = self.cleaned_data['fecha_hora_salida']
        from django.utils import timezone

        if fecha < timezone.now():
            raise ValidationError('La fecha y hora de salida no puede ser en el pasado.')
        return fecha

    def clean(self):
        cleaned_data = super().clean()
        bus = cleaned_data.get('bus')
        conductor = cleaned_data.get('conductor')
        fecha = cleaned_data.get('fecha_hora_salida')

        if bus and conductor and fecha:
            # Verificar conflictos de bus
            bus_conflicto = Salida.objects.filter(
                bus=bus, fecha_hora_salida__date=fecha.date(), estado__in=['PROGRAMADA', 'EN_CURSO']
            )
            if self.instance.pk:
                bus_conflicto = bus_conflicto.exclude(pk=self.instance.pk)
            if bus_conflicto.exists():
                raise ValidationError(f'El bus {bus.placa} ya tiene una salida programada ese día.')

            # Verificar conflictos de conductor
            cond_conflicto = Salida.objects.filter(
                conductor=conductor, fecha_hora_salida__date=fecha.date(), estado__in=['PROGRAMADA', 'EN_CURSO']
            )
            if self.instance.pk:
                cond_conflicto = cond_conflicto.exclude(pk=self.instance.pk)
            if cond_conflicto.exists():
                raise ValidationError(f'El conductor {conductor.nombres} ya tiene una salida programada ese día.')

        return cleaned_data
