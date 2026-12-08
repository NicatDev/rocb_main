from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth.views import (
    INTERNAL_RESET_SESSION_TOKEN,
    PasswordResetCompleteView,
    PasswordResetConfirmView,
    PasswordResetDoneView,
    PasswordResetView,
)
from django.db import transaction
from django.db.models import F
from django.http import HttpResponseRedirect
from django.urls import reverse_lazy
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache

from .registration import RegistrationError, _ip, _rate_limit


class WebsitePasswordResetForm(PasswordResetForm):
    def get_users(self, email):
        # Shared legacy addresses cannot identify a single account safely.
        if get_user_model().objects.filter(email__iexact=email).count() == 1:
            yield from super().get_users(email)


@method_decorator(never_cache, name='dispatch')
class RequestPasswordReset(PasswordResetView):
    template_name = 'account/password_reset.html'
    email_template_name = 'account/emails/password_reset.txt'
    subject_template_name = 'account/emails/password_reset_subject.txt'
    form_class = WebsitePasswordResetForm
    success_url = reverse_lazy('password_reset_done')
    extra_context = {'reset_step': 'request'}

    def form_valid(self, form):
        email = form.cleaned_data['email']
        try:
            _rate_limit('password-reset-ip', _ip(self.request), 20)
            _rate_limit('password-reset-email', email.casefold(), 3)
        except RegistrationError:
            # The same response is returned for unknown and rate-limited addresses.
            return HttpResponseRedirect(self.get_success_url())
        origin = urlsplit(settings.PUBLIC_SITE_URL)
        form.save(
            domain_override=origin.netloc,
            use_https=origin.scheme == 'https',
            from_email=self.from_email,
            email_template_name=self.email_template_name,
            subject_template_name=self.subject_template_name,
        )
        return HttpResponseRedirect(self.get_success_url())


class PasswordResetSent(PasswordResetDoneView):
    template_name = 'account/password_reset.html'
    extra_context = {'reset_step': 'sent'}


class ConfirmPasswordReset(PasswordResetConfirmView):
    template_name = 'account/password_reset.html'
    success_url = reverse_lazy('password_reset_complete')
    extra_context = {'reset_step': 'confirm'}

    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        response['Referrer-Policy'] = 'no-referrer'
        return response

    @transaction.atomic
    def form_valid(self, form):
        users = get_user_model().objects
        users.filter(pk=self.user.pk).update(password=F('password'))
        current = users.filter(pk=self.user.pk, is_active=True).first()
        token = self.request.session.get(INTERNAL_RESET_SESSION_TOKEN)
        if not current or not self.token_generator.check_token(current, token):
            self.validlink = False
            return self.render_to_response(self.get_context_data(form=form), status=400)
        form.user = current
        return super().form_valid(form)


class PasswordResetFinished(PasswordResetCompleteView):
    template_name = 'account/password_reset.html'
    extra_context = {'reset_step': 'complete'}
