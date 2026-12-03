from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _


class RegistrationForm(forms.Form):
    username = forms.CharField(label=_('Username'), max_length=150,
                               validators=User._meta.get_field('username').validators,
                               widget=forms.TextInput(attrs={'autocomplete': 'username', 'autocapitalize': 'none', 'spellcheck': 'false'}))
    first_name = forms.CharField(label=_('First Name'), max_length=150, widget=forms.TextInput(attrs={'autocomplete': 'given-name'}))
    last_name = forms.CharField(label=_('Last Name'), max_length=150, widget=forms.TextInput(attrs={'autocomplete': 'family-name'}))
    email = forms.EmailField(label=_('Email'), max_length=254, widget=forms.EmailInput(attrs={'autocomplete': 'email', 'autocapitalize': 'none', 'spellcheck': 'false'}))
    phone_number = forms.CharField(label=_('Phone Number'), max_length=20, required=False, widget=forms.TextInput(attrs={'type': 'tel', 'autocomplete': 'tel'}))
    organization = forms.CharField(label=_('Organization'), max_length=100, required=False, widget=forms.TextInput(attrs={'autocomplete': 'organization'}))
    position = forms.CharField(label=_('Position'), max_length=100, required=False, widget=forms.TextInput(attrs={'autocomplete': 'organization-title'}))
    password1 = forms.CharField(label=_('Password'), max_length=128, strip=False, widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))
    password2 = forms.CharField(label=_('Confirm password'), max_length=128, strip=False, widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['password1'].help_text = password_validation.password_validators_help_text_html()
        for name, field in self.fields.items():
            field.widget.attrs['aria-describedby'] = f'{name}-help {name}-errors'

    def full_clean(self):
        super().full_clean()
        for name, field in self.fields.items():
            if name in self._errors:
                field.widget.attrs['aria-invalid'] = 'true'

    def clean_username(self):
        value = User.normalize_username(self.cleaned_data['username'])
        if len(value) > 150:
            raise ValidationError(_('Username is too long.'))
        if User.objects.filter(username__iexact=value).exists():
            raise ValidationError(_('This username is already in use. Please choose another or sign in.'))
        return value

    def clean_email(self):
        value = self.cleaned_data['email'].lower()
        if User.objects.filter(email__iexact=value).exists():
            raise ValidationError(_('An account with this email already exists. Sign in or contact support if you are awaiting approval.'))
        return value

    def clean(self):
        data = super().clean()
        password = data.get('password1')
        if password and data.get('password2') and password != data['password2']:
            self.add_error('password2', _('Passwords do not match.'))
        if password:
            user = User(**{key: data.get(key, '') for key in ('username', 'email', 'first_name', 'last_name')})
            try:
                password_validation.validate_password(password, user=user)
            except ValidationError as exc:
                self.add_error('password1', exc)
        return data


class VerificationForm(forms.Form):
    code = forms.RegexField(
        regex=r'^[0-9]{6}$', label=_('Verification code'), max_length=6,
        error_messages={'invalid': _('Enter the six-digit code from your email.')},
        widget=forms.TextInput(attrs={'inputmode': 'numeric', 'autocomplete': 'one-time-code',
                                     'pattern': '[0-9]{6}', 'maxlength': '6', 'spellcheck': 'false',
                                     'aria-describedby': 'code-help code-errors', 'autofocus': True}),
    )

    def __init__(self, data=None, *args, **kwargs):
        if data is not None:
            data = data.copy()
            data['code'] = ''.join(data.get('code', '').split())
        super().__init__(data, *args, **kwargs)

    def full_clean(self):
        super().full_clean()
        if 'code' in self._errors:
            self.fields['code'].widget.attrs['aria-invalid'] = 'true'
