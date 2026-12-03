"""Email-code registration, with database-backed limits shared across workers."""
import ipaddress
import logging
import math
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.db import IntegrityError, OperationalError, transaction
from django.db.models import F
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from registration.models import EmailRegistration, RegistrationRateLimit, VerifiedEmail
from .models import Profile
from .registration_forms import RegistrationForm, VerificationForm

logger = logging.getLogger(__name__)
SESSION_KEY = 'email_registration_id'
CODE_LIFETIME = timedelta(minutes=10)
DRAFT_LIFETIME = timedelta(hours=24)
RESEND_WAIT = 60
MAX_ATTEMPTS = 5
LOCK_TIME = timedelta(minutes=15)
MAX_SENDS = 10


class RegistrationError(Exception):
    def __init__(self, message, status=400, retry_after=0):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


class MailDeliveryError(Exception):
    pass


def _digest(value):
    return salted_hmac('rocb.email-registration', value, algorithm='sha256').hexdigest()


def _code_digest(pending, code):
    return _digest(f'code:{pending.pk}:{code}')


def _rate_limit(scope, identity, limit):
    now = timezone.now()
    bucket = int(now.timestamp()) // 3600
    key = _digest(f'rate:{scope}:{identity}:{bucket}')
    expires = now + timedelta(seconds=3600 - int(now.timestamp()) % 3600)
    RegistrationRateLimit.objects.get_or_create(key=key, defaults={'expires_at': expires})
    updated = RegistrationRateLimit.objects.filter(key=key, count__lt=limit).update(count=F('count') + 1)
    if not updated:
        raise RegistrationError(_('Too many requests. Please try again later.'), 429,
                                max(1, math.ceil((expires - now).total_seconds())))


def _ip(request):
    remote = request.META.get('REMOTE_ADDR', 'unknown')
    try:
        networks = [ipaddress.ip_network(value.strip()) for value in getattr(settings, 'REGISTRATION_TRUSTED_PROXIES', []) if value.strip()]
        current = ipaddress.ip_address(remote)
        forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
        if len(forwarded) > 1024:
            return remote
        for address in reversed(forwarded.split(',')):
            if not any(current in network for network in networks):
                break
            current = ipaddress.ip_address(address.strip())
        return str(current)
    except ValueError:
        return remote


def _pending(request):
    value = request.session.get(SESSION_KEY)
    if not value:
        return None
    # Sessions are server-controlled, but tolerate stale or malformed session values.
    try:
        pending = EmailRegistration.objects.filter(pk=value, expires_at__gt=timezone.now()).first()
    except (ValueError, TypeError, ValidationError):
        pending = None
    if pending is None:
        request.session.pop(SESSION_KEY, None)
        messages.info(request, _('Your registration session has expired. Please enter your details again.'))
    return pending


def _locked_pending(pk):
    # Write first: also serializes this transaction on SQLite, where FOR UPDATE is ignored.
    EmailRegistration.objects.filter(pk=pk).update(updated_at=timezone.now())
    pending = EmailRegistration.objects.select_for_update().filter(pk=pk).first()
    if not pending or pending.expires_at <= timezone.now():
        raise RegistrationError(_('Your registration session has expired. Please start again.'))
    return pending


def _check_locked(pending):
    if pending.locked_until and pending.locked_until > timezone.now():
        seconds = math.ceil((pending.locked_until - timezone.now()).total_seconds())
        raise RegistrationError(_('Too many incorrect codes. Wait 15 minutes, then request a new code.'), 429, seconds)


def _deliver(pending, code):
    context = {'code': code, 'username': pending.username, 'minutes': 10}
    mail = EmailMultiAlternatives(
        _('Your ROCB Europe verification code'),
        render_to_string('account/emails/registration_code.txt', context),
        settings.DEFAULT_FROM_EMAIL, [pending.email],
    )
    mail.attach_alternative(render_to_string('account/emails/registration_code.html', context), 'text/html')
    try:
        if mail.send(fail_silently=False) != 1:
            raise MailDeliveryError()
    except Exception as exc:
        # Do not log passwords, verification codes, recipient addresses or SMTP credentials.
        logger.warning('Registration email delivery failed (%s)', type(exc).__name__)
        raise MailDeliveryError() from exc


def _reserve_email(email):
    # Enforce the cooldown across tabs, sessions and workers, not just one draft.
    now = timezone.now()
    key = _digest('mail-wait:' + email)
    RegistrationRateLimit.objects.get_or_create(key=key, defaults={'expires_at': now})
    RegistrationRateLimit.objects.filter(key=key).update(count=F('count') + 1)
    reservation = RegistrationRateLimit.objects.get(key=key)
    if reservation.expires_at > now:
        raise RegistrationError(_('Please wait before requesting another code.'), 429,
                                math.ceil((reservation.expires_at - now).total_seconds()))
    _rate_limit('mail-email', email, 5)
    reservation.expires_at = now + timedelta(seconds=RESEND_WAIT)
    reservation.save(update_fields=['expires_at'])


def _issue_code(pending):
    _reserve_email(pending.email)
    now = timezone.now()
    for _ in range(8):
        code = f'{secrets.randbelow(1_000_000):06d}'
        digest = _code_digest(pending, code)
        if digest != pending.code_digest:
            break
    else:
        raise MailDeliveryError()
    pending.code_digest = digest
    pending.code_expires_at = now + CODE_LIFETIME
    pending.last_sent_at = now
    pending.send_count += 1
    pending.save()
    _deliver(pending, code)


def _start(request, form):
    _rate_limit('start-ip', _ip(request), 20)
    data = form.cleaned_data
    now = timezone.now()
    password_hash = make_password(data['password1'])
    with transaction.atomic():
        pending = EmailRegistration(
            username=data['username'], email=data['email'], password_hash=password_hash,
            details={key: data.get(key, '') for key in ('first_name', 'last_name', 'phone_number', 'organization', 'position')},
            code_expires_at=now, expires_at=now + DRAFT_LIFETIME, last_sent_at=now,
        )
        _issue_code(pending)
    request.session.pop('registration_initial', None)
    request.session[SESSION_KEY] = str(pending.pk)
    # Persists the browser binding before redirecting; no password or code is in the session.
    request.session.save()


def _claim_identities(pending):
    # Serialize final account creation for either identity across sessions/workers.
    # Always take these locks in the same order to avoid lock-order deadlocks.
    keys = sorted([_digest('claim-user:' + pending.username.casefold()),
                   _digest('claim-email:' + pending.email.casefold())])
    for key in keys:
        RegistrationRateLimit.objects.get_or_create(
            key=key, defaults={'expires_at': timezone.now() + DRAFT_LIFETIME})
        RegistrationRateLimit.objects.filter(key=key).update(
            expires_at=timezone.now() + DRAFT_LIFETIME)


def _verify(request, pk, code):
    error = None
    with transaction.atomic():
        pending = _locked_pending(pk)
        if pending.completed_at:
            return
        _check_locked(pending)
        if pending.attempts >= MAX_ATTEMPTS or not pending.code_digest:
            raise RegistrationError(_('Request a new code before trying again.'))
        if pending.code_expires_at <= timezone.now():
            raise RegistrationError(_('This code has expired. Please request a new code.'))
        if not constant_time_compare(pending.code_digest, _code_digest(pending, code)):
            pending.attempts += 1
            if pending.attempts >= MAX_ATTEMPTS:
                pending.locked_until = timezone.now() + LOCK_TIME
                error = RegistrationError(_('Too many incorrect codes. Wait 15 minutes, then request a new code.'), 429, 900)
            else:
                error = RegistrationError(_('That code is incorrect. Please check your email and try again.'))
            pending.save(update_fields=['attempts', 'locked_until', 'code_digest'])
        else:
            _claim_identities(pending)
            if User.objects.filter(username__iexact=pending.username).exists() or User.objects.filter(email__iexact=pending.email).exists():
                raise RegistrationError(_('An account with these details already exists. Please sign in or change your details.'), 409)
            details = pending.details
            user = User.objects.create(
                username=pending.username, email=pending.email, password=pending.password_hash,
                first_name=details['first_name'], last_name=details['last_name'], is_active=True,
            )
            Profile.objects.create(
                user=user, status='approved', phone_number=details.get('phone_number', ''),
                organization=details.get('organization', ''), position=details.get('position', ''),
            )
            VerifiedEmail.objects.create(user=user, email=pending.email)
            pending.completed_at = timezone.now()
            pending.password_hash = ''
            pending.details = {}
            pending.code_digest = ''
            pending.save(update_fields=['completed_at', 'password_hash', 'details', 'code_digest'])
    # Raise after commit so failed attempts and the lock survive this response.
    if error:
        raise error


def _resend(request, pk):
    _rate_limit('resend-ip', _ip(request), 20)
    with transaction.atomic():
        pending = _locked_pending(pk)
        if pending.completed_at:
            return
        _check_locked(pending)
        wait = RESEND_WAIT - (timezone.now() - pending.last_sent_at).total_seconds()
        if wait > 0:
            raise RegistrationError(_('Please wait before requesting another code.'), 429, math.ceil(wait))
        if pending.send_count >= MAX_SENDS:
            raise RegistrationError(_('You have requested too many codes. Please start again later.'), 429, 3600)
        if pending.attempts >= MAX_ATTEMPTS:
            pending.attempts = 0
            pending.locked_until = None
        # Resending does not reset the failed-attempt budget before a lock expires.
        _issue_code(pending)


def _page(request, form=None, code_form=None, error=None):
    try:
        pending = _pending(request)
    except OperationalError:
        pending = None
        error = RegistrationError(_('The service is busy. Please try again in a moment.'), 503, 5)
    now = timezone.now()
    state = 'complete' if pending and pending.completed_at else 'verify' if pending else 'details'
    def seconds(until):
        return max(0, math.ceil((until - now).total_seconds())) if until else 0
    resend_wait = max(seconds(pending.last_sent_at + timedelta(seconds=RESEND_WAIT)), seconds(pending.locked_until)) if pending else 0
    if error and error.status == 429 and request.POST.get('action') == 'resend':
        resend_wait = max(resend_wait, error.retry_after)
    context = {
        'registration_state': state, 'pending_registration': pending,
        'registration_form': form if form is not None else RegistrationForm(initial=request.session.get('registration_initial', {})),
        'verification_form': code_form if code_form is not None else VerificationForm(),
        'registration_error': str(error) if error else '',
        'code_seconds': seconds(pending.code_expires_at) if pending else 0,
        'resend_seconds': resend_wait,
        'locked_seconds': seconds(pending.locked_until) if pending else 0,
        'can_verify': bool(pending and pending.code_digest and pending.attempts < MAX_ATTEMPTS and pending.code_expires_at > now and not seconds(pending.locked_until)),
    }
    response = render(request, 'register.html', context, status=error.status if error else 200)
    if error and error.retry_after:
        response['Retry-After'] = str(error.retry_after)
    return response


@sensitive_post_parameters('password1', 'password2', 'code')
@never_cache
@require_http_methods(['GET', 'POST'])
def register_view(request):
    if request.user.is_authenticated:
        return redirect('profile_view')
    if request.method == 'GET':
        return _page(request)
    form = code_form = None
    try:
        pending = _pending(request)
        action = request.POST.get('action', 'start')
        if action == 'start':
            if pending:
                return redirect('register')
            form = RegistrationForm(request.POST)
            _rate_limit('form-ip', _ip(request), 60)
            if not form.is_valid():
                return _page(request, form=form, error=RegistrationError(_('Please correct the highlighted fields.')))
            _start(request, form)
        elif action in ('verify', 'resend', 'restart'):
            if not pending or request.POST.get('registration_id') != str(pending.pk):
                raise RegistrationError(_('This form is out of date. Refresh the page and try again.'), 409)
            if action == 'restart':
                if not pending.completed_at:
                    with transaction.atomic():
                        draft = _locked_pending(pending.pk)
                        if not draft.completed_at:
                            request.session['registration_initial'] = {**draft.details, 'username': draft.username, 'email': draft.email}
                            draft.delete()
                request.session.pop(SESSION_KEY, None)
                return redirect('register')
            if pending.completed_at:
                return redirect('register')
            if action == 'verify':
                _rate_limit('verify-ip', _ip(request), 30)
                code_form = VerificationForm(request.POST)
                if not code_form.is_valid():
                    return _page(request, code_form=code_form, error=RegistrationError(_('Enter the six-digit code from your email.')))
                _verify(request, pending.pk, code_form.cleaned_data['code'])
            else:
                _resend(request, pending.pk)
                messages.success(request, _('A new code has been sent. Use the most recent email.'))
        else:
            raise RegistrationError(_('Invalid request.'))
        return redirect('register')
    except RegistrationError as exc:
        return _page(request, form=form, code_form=code_form, error=exc)
    except MailDeliveryError:
        return _page(request, form=form, error=RegistrationError(_('We could not send your email. Please try again in a moment.'), 503))
    except IntegrityError:
        return _page(request, form=form, error=RegistrationError(_('These account details are no longer available. Please sign in or change your details.'), 409))
    except OperationalError:
        logger.warning('Registration database temporarily unavailable')
        return _page(request, form=form, code_form=code_form, error=RegistrationError(_('The service is busy. Please try again in a moment.'), 503, 5))


@never_cache
def registration_csrf_failure(request, reason=''):
    match = getattr(request, 'resolver_match', None)
    if match and match.view_name == 'login':
        from .login import login_csrf_failure
        return login_csrf_failure(request)
    if request.path.rstrip('/').endswith('/register'):
        return _page(request, error=RegistrationError(
            _('Your form has expired. Refresh this page and try again.'), 403))
    from django.views.csrf import csrf_failure
    return csrf_failure(request, reason=reason)
