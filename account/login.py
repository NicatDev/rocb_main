"""Website sign-in with fresh CSRF preparation and safe retry behavior."""
from django.contrib.auth import login as auth_login
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth import get_user_model
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods
from urllib.parse import urlsplit


def _next_url(request):
    value = request.POST.get('next', '') if request.method == 'POST' else request.GET.get('next', '')
    if not url_has_allowed_host_and_scheme(value, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return ''
    if not urlsplit(value).scheme and not value.startswith('/'):
        return ''
    # A sign-in link must not redirect an authenticated user back to itself forever.
    if urlsplit(value).path.rstrip('/') == reverse('login').rstrip('/'):
        return ''
    return value


class WebsiteAuthenticationForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].max_length = 254

    def clean(self):
        identifier = self.cleaned_data.get('username', '')
        if '@' in identifier:
            users = get_user_model().objects
            if not users.filter(username=identifier).exists():
                matches = list(users.filter(email__iexact=identifier).values_list('username', flat=True)[:2])
                if len(matches) == 1:
                    self.cleaned_data['username'] = matches[0]
        return super().clean()


def _login_page(request, error='', status=200):
    return render(request, 'login.html', {
        'login_error': error,
        'login_username': request.POST.get('username', '')[:254] if request.method == 'POST' else '',
        'next_url': _next_url(request),
    }, status=status)


@sensitive_post_parameters('password')
@never_cache
@require_http_methods(['GET', 'POST'])
def login_view(request):
    if request.user.is_authenticated:
        return redirect(_next_url(request) or 'home')
    if request.method == 'POST':
        form = WebsiteAuthenticationForm(request=request, data=request.POST)
        if form.is_valid():
            auth_login(request, form.get_user())
            if not request.POST.get('rememberme'):
                request.session.set_expiry(0)
            return redirect(_next_url(request) or 'home')
        return _login_page(request, error=_('Invalid username or password.'))
    return _login_page(request)


@never_cache
@require_GET
def login_csrf_token(request):
    # Same-origin JavaScript can read this token. Cross-origin pages cannot.
    # Credentials are never sent to this endpoint and no authentication occurs here.
    return JsonResponse({
        'csrf_token': get_token(request),
        'authenticated': request.user.is_authenticated,
        'redirect_url': _next_url(request) or reverse('home'),
    })


@sensitive_post_parameters('password')
@never_cache
def login_csrf_failure(request):
    # Render a fresh, protected form; never retry rejected credentials on the server.
    return _login_page(request, error=_(
        'Your sign-in form has been refreshed. Please enter your password and try again.'), status=403)
