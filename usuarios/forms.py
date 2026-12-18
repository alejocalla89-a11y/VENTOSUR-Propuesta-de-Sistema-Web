"""
Formularios para la app Usuarios.
"""

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordChangeForm
from django.core.exceptions import ValidationError

from flota.models import Agencia

Usuario = get_user_model()


class UsuarioCreateForm(forms.ModelForm):
    """Formulario para crear un nuevo usuario."""

    password1 = forms.CharField(
        label='Contraseña',
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'new-password'}),
        help_text='Mínimo 8 caracteres, no completamente numérica.',
    )
    password2 = forms.CharField(
        label='Confirmar Contraseña',
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'new-password'}),
    )

    class Meta:
        model = Usuario
        fields = ['username', 'first_name', 'last_name', 'email', 'dni', 'rol', 'agencia', 'is_active']
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'off'}),
            'first_name': forms.TextInput(attrs={'class': 'form-control'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'dni': forms.TextInput(attrs={'class': 'form-control', 'maxlength': '8'}),
            'rol': forms.Select(attrs={'class': 'form-select'}),
            'agencia': forms.Select(attrs={'class': 'form-select'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        self.request_user = kwargs.pop('request_user', None)
        super().__init__(*args, **kwargs)
        self.fields['agencia'].queryset = Agencia.objects.filter(activo=True).order_by('ciudad', 'nombre')
        self.fields['agencia'].required = False
        self.fields['agencia'].empty_label = '— Sin agencia (global) —'
        self.fields['is_active'].initial = True
        # Un jefe de agencia no puede crear administradores
        if self.request_user and not (self.request_user.is_superuser or self.request_user.rol == 'ADMIN'):
            self.fields['rol'].choices = [(v, label) for v, label in Usuario.ROLES if v != 'ADMIN']

    def clean_dni(self):
        dni = (self.cleaned_data.get('dni') or '').strip()
        if dni and (not dni.isdigit() or len(dni) != 8):
            raise ValidationError('El DNI debe tener exactamente 8 dígitos numéricos.')
        return dni or None

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get('password1')
        p2 = cleaned.get('password2')
        if p1 and p2 and p1 != p2:
            raise ValidationError('Las contraseñas no coinciden.')
        if p1 and len(p1) < 8:
            raise ValidationError('La contraseña debe tener al menos 8 caracteres.')
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data['password1'])
        if commit:
            user.save()
        return user


class UsuarioEditForm(forms.ModelForm):
    """Formulario para editar un usuario existente (sin contraseña)."""

    class Meta:
        model = Usuario
        fields = ['username', 'first_name', 'last_name', 'email', 'dni', 'rol', 'agencia', 'is_active']
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control'}),
            'first_name': forms.TextInput(attrs={'class': 'form-control'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'dni': forms.TextInput(attrs={'class': 'form-control', 'maxlength': '8'}),
            'rol': forms.Select(attrs={'class': 'form-select'}),
            'agencia': forms.Select(attrs={'class': 'form-select'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        self.request_user = kwargs.pop('request_user', None)
        super().__init__(*args, **kwargs)
        self.fields['agencia'].queryset = Agencia.objects.filter(activo=True).order_by('ciudad', 'nombre')
        self.fields['agencia'].required = False
        self.fields['agencia'].empty_label = '— Sin agencia (global) —'
        if self.request_user and not (self.request_user.is_superuser or self.request_user.rol == 'ADMIN'):
            self.fields['rol'].choices = [(v, label) for v, label in Usuario.ROLES if v != 'ADMIN']

    def clean_dni(self):
        dni = (self.cleaned_data.get('dni') or '').strip()
        if dni and (not dni.isdigit() or len(dni) != 8):
            raise ValidationError('El DNI debe tener exactamente 8 dígitos numéricos.')
        return dni or None

    def clean(self):
        cleaned = super().clean()
        # Evitar que un jefe desactive/edite al admin o se quite su propio acceso
        if self.request_user and self.instance == self.request_user:
            if cleaned.get('is_active') is False:
                raise ValidationError('No puedes desactivar tu propia cuenta.')
        return cleaned


class PerfilForm(forms.ModelForm):
    """Formulario para que un usuario edite su propio perfil."""

    class Meta:
        model = Usuario
        fields = ['first_name', 'last_name', 'email', 'dni']
        widgets = {
            'first_name': forms.TextInput(attrs={'class': 'form-control'}),
            'last_name': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'dni': forms.TextInput(attrs={'class': 'form-control', 'maxlength': '8'}),
        }

    def clean_dni(self):
        dni = (self.cleaned_data.get('dni') or '').strip()
        if dni and (not dni.isdigit() or len(dni) != 8):
            raise ValidationError('El DNI debe tener exactamente 8 dígitos numéricos.')
        return dni or None


class CambiarPasswordForm(PasswordChangeForm):
    """PasswordChangeForm con estilos Bootstrap."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.update({'class': 'form-control'})
