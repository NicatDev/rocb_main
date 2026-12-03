import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation

from account.models import Profile
from account.registration import SESSION_KEY, _digest
from .models import EmailRegistration, RegistrationRateLimit, VerifiedEmail


class RegistrationTests(TestCase):
    def setUp(self):
        self.language = translation.override('en')
        self.language.__enter__()
        self.addCleanup(self.language.__exit__, None, None, None)
        self.url = reverse('register')
        self.data = dict(username='new.member', email='Member@Example.com', first_name='Ayla',
                         last_name='Aliyeva', password1='Rocb!9RiverSun27', password2='Rocb!9RiverSun27',
                         organization='Regional Office', position='Officer', phone_number='+994501234567')

    def start(self, client=None, code=123456, **changes):
        client = client or self.client
        with patch('account.registration.secrets.randbelow', return_value=code):
            response = client.post(self.url, {**self.data, **changes})
        self.assertEqual(response.status_code, 302)
        return EmailRegistration.objects.get(pk=client.session[SESSION_KEY])

    def action(self, pending, action='verify', code='123456', client=None, **extra):
        return (client or self.client).post(self.url, {'action': action, 'registration_id': str(pending.pk), 'code': code, **extra})

    def ready_to_resend(self, pending):
        EmailRegistration.objects.filter(pk=pending.pk).update(last_sent_at=timezone.now() - timedelta(seconds=61))
        RegistrationRateLimit.objects.filter(key=_digest('mail-wait:' + pending.email)).update(expires_at=timezone.now() - timedelta(seconds=1))

    def test_registration_does_not_create_or_activate_user_before_code(self):
        pending = self.start()
        self.assertEqual(User.objects.count(), 0)
        self.assertEqual(Profile.objects.count(), 0)
        self.assertEqual(pending.email, 'member@example.com')
        self.assertNotEqual(pending.password_hash, self.data['password1'])
        self.assertNotIn('123456', pending.code_digest)
        self.assertNotIn(self.data['password1'], str(dict(self.client.session)))
        self.assertNotIn('123456', str(dict(self.client.session)))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('123456', mail.outbox[0].body)
        self.assertEqual(mail.outbox[0].to, ['member@example.com'])
        self.assertEqual(mail.outbox[0].alternatives[0][1], 'text/html')
        self.assertFalse(self.client.login(username=self.data['username'], password=self.data['password1']))

    def test_correct_code_creates_active_approved_account_and_can_login(self):
        pending = self.start()
        response = self.action(pending)
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username=self.data['username'])
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertEqual(user.profile.status, 'approved')
        self.assertEqual(user.profile.organization, self.data['organization'])
        self.assertEqual(user.verified_registration_email.email, 'member@example.com')
        self.assertTrue(self.client.login(username=user.username, password=self.data['password1']))
        pending.refresh_from_db()
        self.assertIsNotNone(pending.completed_at)
        self.assertEqual((pending.password_hash, pending.code_digest, pending.details), ('', '', {}))

    def test_duplicate_verification_and_resend_after_success_are_idempotent(self):
        pending = self.start()
        for action in ('verify', 'verify', 'resend'):
            self.assertEqual(self.action(pending, action).status_code, 302)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(VerifiedEmail.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertContains(self.client.get(self.url), 'Your email is verified')

    def test_success_retry_does_not_reactivate_an_administratively_disabled_account(self):
        pending = self.start()
        self.action(pending)
        User.objects.update(is_active=False)
        self.action(pending)
        self.assertFalse(User.objects.get().is_active)

    def test_wrong_code_is_counted_and_does_not_create_account(self):
        pending = self.start()
        response = self.action(pending, code='654321')
        self.assertEqual(response.status_code, 400)
        pending.refresh_from_db()
        self.assertEqual(pending.attempts, 1)
        self.assertEqual(User.objects.count(), 0)
        self.assertContains(response, 'That code is incorrect', status_code=400)

    def test_five_wrong_codes_lock_verification_and_resend(self):
        pending = self.start()
        for index in range(5):
            response = self.action(pending, code='654321')
            self.assertEqual(response.status_code, 429 if index == 4 else 400)
        self.assertIn('Retry-After', response)
        self.assertEqual(self.action(pending).status_code, 429)
        self.ready_to_resend(pending)
        self.assertEqual(self.action(pending, 'resend').status_code, 429)
        self.assertEqual(User.objects.count(), 0)

    def test_lock_expiry_requires_new_code_then_allows_recovery(self):
        pending = self.start()
        EmailRegistration.objects.filter(pk=pending.pk).update(attempts=5, locked_until=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.action(pending).status_code, 400)
        self.ready_to_resend(pending)
        with patch('account.registration.secrets.randbelow', return_value=234567):
            self.assertEqual(self.action(pending, 'resend').status_code, 302)
        pending.refresh_from_db()
        self.assertEqual(pending.attempts, 0)
        self.assertIsNone(pending.locked_until)
        self.assertEqual(self.action(pending, code='234567').status_code, 302)
        self.assertEqual(User.objects.count(), 1)

    def test_expired_code_cannot_create_account(self):
        pending = self.start()
        EmailRegistration.objects.filter(pk=pending.pk).update(code_expires_at=timezone.now() - timedelta(seconds=1))
        response = self.action(pending)
        self.assertContains(response, 'This code has expired', status_code=400)
        self.assertEqual(User.objects.count(), 0)
        self.assertFalse(response.context['can_verify'])

    def test_expired_draft_returns_to_registration(self):
        pending = self.start()
        EmailRegistration.objects.filter(pk=pending.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        response = self.client.get(self.url)
        self.assertEqual(response.context['registration_state'], 'details')
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertEqual(self.action(pending).status_code, 409)

    def test_resend_cooldown_is_enforced_on_server(self):
        pending = self.start()
        response = self.action(pending, 'resend')
        self.assertEqual(response.status_code, 429)
        self.assertGreater(int(response['Retry-After']), 0)
        self.assertEqual(len(mail.outbox), 1)

    def test_new_code_invalidates_old_and_does_not_reset_bad_attempts(self):
        pending = self.start()
        self.action(pending, code='654321')
        self.ready_to_resend(pending)
        with patch('account.registration.secrets.randbelow', return_value=234567):
            self.assertEqual(self.action(pending, 'resend').status_code, 302)
        pending.refresh_from_db()
        self.assertEqual(pending.attempts, 1)
        self.assertEqual(self.action(pending).status_code, 400)
        self.assertEqual(self.action(pending, code='234567').status_code, 302)

    def test_generated_code_does_not_repeat_previous_code(self):
        pending = self.start()
        self.ready_to_resend(pending)
        with patch('account.registration.secrets.randbelow', side_effect=[123456, 234567]):
            self.assertEqual(self.action(pending, 'resend').status_code, 302)
        self.assertIn('234567', mail.outbox[-1].body)

    def test_leading_zero_and_pasted_spaced_code_work(self):
        pending = self.start(code=1234)
        self.assertIn('001234', mail.outbox[0].body)
        self.assertEqual(self.action(pending, code='001 234').status_code, 302)
        self.assertEqual(User.objects.count(), 1)

    def test_malformed_or_missing_code_is_rejected(self):
        pending = self.start()
        for code in ('', '123', '1234567', 'abcdef', '１２３４５６'):
            self.assertEqual(self.action(pending, code=code).status_code, 400)
        self.assertEqual(User.objects.count(), 0)

    def test_session_binding_prevents_using_another_browsers_code(self):
        pending = self.start()
        other = Client()
        self.assertEqual(self.action(pending, client=other).status_code, 409)
        self.assertEqual(self.action(pending, 'resend', client=other).status_code, 409)
        self.assertEqual(self.action(pending, 'restart', client=other).status_code, 409)
        self.assertEqual(User.objects.count(), 0)

    def test_stale_tab_cannot_verify_new_draft(self):
        old = self.start()
        self.action(old, 'restart')
        RegistrationRateLimit.objects.filter(key=_digest('mail-wait:' + old.email)).update(expires_at=timezone.now() - timedelta(seconds=1))
        new = self.start(code=234567)
        self.assertEqual(self.action(old).status_code, 409)
        self.assertEqual(self.action(new, code='234567').status_code, 302)

    def test_restart_clears_draft_and_preserves_only_nonsecret_details(self):
        pending = self.start()
        response = self.action(pending, 'restart')
        self.assertEqual(response.status_code, 302)
        self.assertFalse(EmailRegistration.objects.filter(pk=pending.pk).exists())
        self.assertNotIn(SESSION_KEY, self.client.session)
        initial = self.client.session['registration_initial']
        self.assertEqual(initial['email'], 'member@example.com')
        self.assertNotIn('password1', initial)
        self.assertNotIn('password_hash', initial)
        response = self.client.get(self.url)
        self.assertContains(response, 'value="member@example.com"')
        self.assertNotContains(response, self.data['password1'])

    def test_refresh_resumes_verification_without_sending_new_email(self):
        self.start()
        for _ in range(2):
            response = self.client.get(self.url)
            self.assertEqual(response.context['registration_state'], 'verify')
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('no-store', response['Cache-Control'])

    def test_double_start_does_not_send_duplicate_codes(self):
        self.start()
        self.assertEqual(self.client.post(self.url, self.data).status_code, 302)
        self.assertEqual(EmailRegistration.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)

    def test_delivery_failure_rolls_back_draft_and_can_be_retried(self):
        with patch('account.registration.EmailMultiAlternatives.send', side_effect=OSError('SMTP unavailable')):
            response = self.client.post(self.url, self.data)
        self.assertContains(response, 'We could not send your email', status_code=503)
        self.assertEqual(EmailRegistration.objects.count(), 0)
        self.assertEqual(User.objects.count(), 0)
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.start()

    def test_zero_delivery_result_is_an_error(self):
        with patch('account.registration.EmailMultiAlternatives.send', return_value=0):
            self.assertEqual(self.client.post(self.url, self.data).status_code, 503)
        self.assertEqual(EmailRegistration.objects.count(), 0)

    def test_failed_resend_keeps_previous_code_valid(self):
        pending = self.start()
        self.ready_to_resend(pending)
        old_digest = pending.code_digest
        with patch('account.registration.EmailMultiAlternatives.send', side_effect=OSError()), patch('account.registration.secrets.randbelow', return_value=234567):
            self.assertEqual(self.action(pending, 'resend').status_code, 503)
        pending.refresh_from_db()
        self.assertEqual(pending.code_digest, old_digest)
        self.assertEqual(pending.send_count, 1)
        self.assertEqual(self.action(pending).status_code, 302)

    def test_case_insensitive_existing_username_and_email_are_rejected(self):
        User.objects.create_user(username='NEW.MEMBER', email='other@example.com', password='unchanged')
        self.assertEqual(self.client.post(self.url, self.data).status_code, 400)
        User.objects.all().delete()
        User.objects.create_user(username='existing', email='MEMBER@EXAMPLE.COM', password='unchanged', is_active=False)
        self.assertEqual(self.client.post(self.url, self.data).status_code, 400)
        self.assertEqual(EmailRegistration.objects.count(), 0)
        self.assertFalse(User.objects.get().is_active)

    def test_account_created_between_send_and_verify_is_not_overwritten(self):
        pending = self.start()
        existing = User.objects.create_user(username='another', email='MEMBER@example.com', password='existing', is_active=False)
        self.assertEqual(self.action(pending).status_code, 409)
        existing.refresh_from_db()
        self.assertFalse(existing.is_active)
        self.assertTrue(existing.check_password('existing'))
        self.assertEqual(VerifiedEmail.objects.count(), 0)

    def test_shared_pending_identity_does_not_reserve_or_hijack_account(self):
        first = self.start()
        second_client = Client()
        self.ready_to_resend(first)
        second = self.start(client=second_client, code=234567, password1='Other!9Password27', password2='Other!9Password27')
        self.assertEqual(self.action(second, client=second_client, code='234567').status_code, 302)
        self.assertEqual(self.action(first).status_code, 409)
        self.assertEqual(User.objects.count(), 1)
        self.assertTrue(User.objects.get().check_password('Other!9Password27'))

    def test_profile_failure_rolls_back_user_and_preserves_challenge(self):
        pending = self.start()
        from django.db import IntegrityError
        with patch('account.registration.Profile.objects.create', side_effect=IntegrityError()):
            self.assertEqual(self.action(pending).status_code, 409)
        self.assertEqual(User.objects.count(), 0)
        pending.refresh_from_db()
        self.assertIsNone(pending.completed_at)
        self.assertEqual(self.action(pending).status_code, 302)

    def test_validation_enforces_required_fields_lengths_email_and_password_strength(self):
        bad_values = ({'username': ''}, {'username': 'bad user'}, {'first_name': ''}, {'last_name': ''},
                      {'email': 'not-an-email'}, {'email': ''}, {'organization': 'a' * 101},
                      {'phone_number': '1' * 21}, {'position': 'x' * 101}, {'first_name': 'a' * 151},
                      {'password2': 'mismatch'}, {'password1': '123', 'password2': '123'})
        for change in bad_values:
            with self.subTest(change=change):
                response = self.client.post(self.url, {**self.data, **change})
                self.assertEqual(response.status_code, 400)
                self.assertNotContains(response, self.data['password1'], status_code=400)
        self.assertEqual(EmailRegistration.objects.count(), 0)
        self.assertEqual(User.objects.count(), 0)

    def test_csrf_is_required(self):
        client = Client(enforce_csrf_checks=True)
        client.get(self.url)
        rejected = client.post(self.url, self.data)
        self.assertContains(rejected, 'Your form has expired', status_code=403)
        token = client.cookies['csrftoken'].value
        with patch('account.registration.secrets.randbelow', return_value=123456):
            response = client.post(self.url, {**self.data, 'csrfmiddlewaretoken': token})
        self.assertEqual(response.status_code, 302)
        pending = EmailRegistration.objects.get(pk=client.session[SESSION_KEY])
        self.assertEqual(self.action(pending, client=client).status_code, 403)

    def test_email_send_budget_is_shared_across_browsers_and_ip_addresses(self):
        now = timezone.now().replace(minute=0, second=0, microsecond=0)
        for index in range(5):
            client = Client(REMOTE_ADDR=f'198.51.100.{index + 1}')
            with patch('account.registration.timezone.now', return_value=now + timedelta(seconds=61 * index)):
                self.start(client=client)
        client = Client(REMOTE_ADDR='198.51.100.10')
        with patch('account.registration.timezone.now', return_value=now + timedelta(seconds=61 * 6)):
            response = client.post(self.url, self.data)
        self.assertEqual(response.status_code, 429)
        self.assertIn('Retry-After', response)
        self.assertEqual(len(mail.outbox), 5)

    def test_new_browser_or_restart_cannot_bypass_destination_cooldown(self):
        pending = self.start()
        other = Client(REMOTE_ADDR='198.51.100.20')
        self.assertEqual(other.post(self.url, self.data).status_code, 429)
        self.action(pending, 'restart')
        response = self.client.post(self.url, self.data)
        self.assertEqual(response.status_code, 429)
        self.assertIn('Retry-After', response)
        self.assertEqual(len(mail.outbox), 1)

    def test_verify_ip_budget_cannot_be_bypassed_with_malformed_codes(self):
        pending = self.start()
        for _ in range(30):
            self.assertEqual(self.action(pending, code='x').status_code, 400)
        self.assertEqual(self.action(pending, code='x').status_code, 429)

    def test_total_resend_limit(self):
        pending = self.start()
        self.ready_to_resend(pending)
        EmailRegistration.objects.filter(pk=pending.pk).update(send_count=10)
        self.assertEqual(self.action(pending, 'resend').status_code, 429)
        self.assertEqual(len(mail.outbox), 1)

    def test_malformed_session_id_is_discarded(self):
        session = self.client.session
        session[SESSION_KEY] = 'not-a-uuid'
        session.save()
        self.assertEqual(self.client.get(self.url).context['registration_state'], 'details')

    def test_authenticated_user_is_redirected(self):
        user = User.objects.create_user(username='signed-in', password='test')
        self.client.force_login(user)
        self.assertRedirects(self.client.get(self.url), reverse('profile_view'), fetch_redirect_response=False)

    def test_invalid_action_and_unsafe_methods_do_not_mutate(self):
        self.assertEqual(self.client.post(self.url, {'action': 'approve'}).status_code, 400)
        self.assertEqual(self.client.put(self.url).status_code, 405)
        self.assertEqual(EmailRegistration.objects.count(), 0)

    def test_legacy_pending_accounts_are_not_activated(self):
        old = User.objects.create_user(username='legacy', email='legacy@example.com', is_active=False)
        Profile.objects.create(user=old, status='pending')
        pending = self.start()
        self.action(pending)
        old.refresh_from_db()
        self.assertFalse(old.is_active)
        self.assertEqual(old.profile.status, 'pending')

    def test_html_is_escaped_and_not_rendered_from_user_data(self):
        self.start(first_name='<script>alert(1)</script>')
        pending = EmailRegistration.objects.get()
        self.action(pending, 'restart')
        response = self.client.get(self.url)
        self.assertNotContains(response, 'value="<script>')
        self.assertContains(response, '&lt;script&gt;')

    def test_cleanup_only_removes_expired_drafts_and_limits(self):
        pending = self.start()
        active_count = RegistrationRateLimit.objects.count()
        RegistrationRateLimit.objects.create(key='expired', expires_at=timezone.now() - timedelta(seconds=1))
        call_command('cleanup_registrations', verbosity=0)
        self.assertTrue(EmailRegistration.objects.filter(pk=pending.pk).exists())
        self.assertEqual(RegistrationRateLimit.objects.count(), active_count)
        EmailRegistration.objects.filter(pk=pending.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        call_command('cleanup_registrations', verbosity=0)
        self.assertEqual(EmailRegistration.objects.count(), 0)

    @override_settings(REGISTRATION_TRUSTED_PROXIES=[])
    def test_untrusted_forwarded_headers_do_not_change_rate_identity(self):
        from account.registration import _ip
        from django.test import RequestFactory
        request = RequestFactory().get('/', REMOTE_ADDR='198.51.100.8', HTTP_X_FORWARDED_FOR='192.0.2.9')
        self.assertEqual(_ip(request), '198.51.100.8')

    @override_settings(REGISTRATION_TRUSTED_PROXIES=['127.0.0.1/32'])
    def test_trusted_proxy_uses_closest_untrusted_client(self):
        from account.registration import _ip
        from django.test import RequestFactory
        request = RequestFactory().get('/', REMOTE_ADDR='127.0.0.1', HTTP_X_FORWARDED_FOR='192.0.2.99, 198.51.100.8')
        self.assertEqual(_ip(request), '198.51.100.8')

    def test_russian_registration_and_verification_are_localized(self):
        with translation.override('ru'):
            url = reverse('register')
        response = self.client.get(url)
        self.assertContains(response, 'Создайте аккаунт')
        self.assertContains(response, 'lang="ru"')


class ConcurrentVerificationTests(TransactionTestCase):
    def test_simultaneous_verification_creates_at_most_one_account(self):
        url = '/en/register'
        data = dict(username='concurrent', email='concurrent@example.com', first_name='Test', last_name='Member',
                    password1='River!9Clouds27', password2='River!9Clouds27')
        clients = [Client(), Client()]
        pending_ids = []
        with patch('account.registration.secrets.randbelow', return_value=123456):
            for client in clients:
                self.assertEqual(client.post(url, data).status_code, 302)
                pending_ids.append(client.session[SESSION_KEY])
                RegistrationRateLimit.objects.filter(key=_digest('mail-wait:concurrent@example.com')).update(expires_at=timezone.now() - timedelta(seconds=1))

        def verify(index):
            close_old_connections()
            try:
                response = clients[index].post(url, {'action': 'verify', 'registration_id': pending_ids[index], 'code': '123456'})
                return response.status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(verify, (0, 1)))
        # SQLite may return a retryable lock response; Postgres waits for the row lock.
        self.assertTrue(all(code in (302, 409, 503) for code in results), results)
        if not User.objects.filter(username='concurrent').exists():
            self.assertEqual(verify(0), 302)
        self.assertEqual(User.objects.filter(email='concurrent@example.com').count(), 1)
        self.assertEqual(VerifiedEmail.objects.count(), 1)
