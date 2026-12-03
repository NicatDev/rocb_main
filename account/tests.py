import re
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.middleware.csrf import _get_new_csrf_string
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from account.registration import SESSION_KEY


class LoginRecoveryTests(TestCase):
    def setUp(self):
        self.language = translation.override('en')
        self.language.__enter__()
        self.addCleanup(self.language.__exit__, None, None, None)
        self.client = Client(enforce_csrf_checks=True)
        self.user = User.objects.create_user(username='verified.member', email='verified@example.com', password='River!9Clouds27')
        self.login_url = reverse('login')
        self.csrf_url = reverse('login_csrf_token')

    def prepare(self, **params):
        response = self.client.get(self.csrf_url, params)
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        return response.json()

    def sign_in(self, **changes):
        token = self.prepare()['csrf_token']
        return self.client.post(self.login_url, {
            'username': self.user.username, 'password': 'River!9Clouds27',
            'csrfmiddlewaretoken': token, **changes,
        })

    def test_login_page_is_never_cached_and_contains_same_origin_preparation(self):
        response = self.client.get(self.login_url)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertContains(response, f'data-csrf-url="{self.csrf_url}"')
        self.assertContains(response, f'action="{self.login_url}"')

    def test_preparation_returns_current_token_without_authenticating(self):
        data = self.prepare()
        self.assertFalse(data['authenticated'])
        self.assertTrue(data['csrf_token'])
        self.assertNotIn('_auth_user_id', self.client.session)
        response = self.client.post(self.login_url, {
            'username': self.user.username, 'password': 'River!9Clouds27',
            'csrfmiddlewaretoken': data['csrf_token'],
        })
        self.assertRedirects(response, reverse('home'), fetch_redirect_response=False)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.user.pk))

    def test_fresh_preparation_recovers_from_a_stale_form_before_login_post(self):
        page = self.client.get(self.login_url)
        stale = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.content.decode()).group(1)
        # Simulate another tab rotating the shared CSRF cookie after this form was rendered.
        self.client.cookies[settings.CSRF_COOKIE_NAME] = _get_new_csrf_string()
        fresh = self.prepare()['csrf_token']
        self.assertNotEqual(fresh, stale)
        response = self.client.post(self.login_url, {
            'username': self.user.username, 'password': 'River!9Clouds27', 'csrfmiddlewaretoken': fresh,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.user.pk))

    def test_rejected_stale_post_gets_fresh_form_without_replaying_credentials(self):
        stale = self.prepare()['csrf_token']
        self.client.cookies[settings.CSRF_COOKIE_NAME] = _get_new_csrf_string()
        response = self.client.post(self.login_url, {
            'username': self.user.username, 'password': 'River!9Clouds27', 'csrfmiddlewaretoken': stale,
        })
        self.assertContains(response, 'Your sign-in form has been refreshed', status_code=403)
        self.assertContains(response, 'value="verified.member"', status_code=403)
        self.assertNotContains(response, 'River!9Clouds27', status_code=403)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertNotIn('_auth_user_id', self.client.session)
        self.user.refresh_from_db()
        self.assertIsNone(self.user.last_login)
        # The returned page already has a usable token: no manual refresh is needed.
        fresh = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', response.content.decode()).group(1)
        response = self.client.post(self.login_url, {
            'username': self.user.username, 'password': 'River!9Clouds27', 'csrfmiddlewaretoken': fresh,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.user.pk))

    def test_missing_csrf_and_wrong_origin_cannot_authenticate(self):
        rejected = self.client.post(self.login_url, {'username': self.user.username, 'password': 'River!9Clouds27'})
        self.assertEqual(rejected.status_code, 403)
        token = self.prepare()['csrf_token']
        rejected = self.client.post(self.login_url, {
            'username': self.user.username, 'password': 'River!9Clouds27', 'csrfmiddlewaretoken': token,
        }, HTTP_ORIGIN='https://untrusted.example')
        self.assertEqual(rejected.status_code, 403)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_preparation_detects_login_completed_in_another_tab(self):
        self.assertEqual(self.sign_in().status_code, 302)
        data = self.prepare(next=reverse('profile_view'))
        self.assertTrue(data['authenticated'])
        self.assertEqual(data['redirect_url'], reverse('profile_view'))
        self.assertRedirects(self.client.get(self.login_url), reverse('home'), fetch_redirect_response=False)

    @override_settings(CSRF_COOKIE_HTTPONLY=True)
    def test_preparation_also_works_with_http_only_csrf_cookie(self):
        self.assertEqual(self.sign_in().status_code, 302)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.user.pk))

    @override_settings(CSRF_USE_SESSIONS=True)
    def test_preparation_also_works_with_session_based_csrf(self):
        self.assertEqual(self.sign_in().status_code, 302)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.user.pk))

    def test_wrong_password_keeps_username_but_never_echoes_password(self):
        response = self.sign_in(password='incorrect-secret-value')
        self.assertContains(response, 'Invalid username or password.')
        self.assertContains(response, 'value="verified.member"')
        self.assertNotContains(response, 'incorrect-secret-value')
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertIn('no-store', response['Cache-Control'])

    def test_inactive_account_remains_blocked(self):
        self.user.is_active = False
        self.user.save(update_fields=['is_active'])
        self.assertContains(self.sign_in(), 'Invalid username or password.')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_next_redirect_cannot_leave_the_site_or_loop_to_login(self):
        for destination in ('https://untrusted.example', '//untrusted.example', 'not-a-route', self.login_url):
            with self.subTest(destination=destination):
                self.assertEqual(self.prepare(next=destination)['redirect_url'], reverse('home'))
        response = self.sign_in(next='https://untrusted.example')
        self.assertRedirects(response, reverse('home'), fetch_redirect_response=False)

    def test_safe_next_redirect_is_preserved(self):
        response = self.sign_in(next=reverse('profile_view'))
        self.assertRedirects(response, reverse('profile_view'), fetch_redirect_response=False)

    def test_preparation_endpoint_rejects_post(self):
        token = self.prepare()['csrf_token']
        self.assertEqual(self.client.post(self.csrf_url, {'csrfmiddlewaretoken': token}).status_code, 405)

    def test_non_login_csrf_failure_uses_existing_default_handler(self):
        response = self.client.post(reverse('change_password'), {})
        self.assertEqual(response.status_code, 403)
        self.assertNotContains(response, 'Your sign-in form has been refreshed', status_code=403)

    def test_verified_registration_can_sign_in_with_a_refreshed_token(self):
        register_url = reverse('register')
        page = self.client.get(register_url)
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.content.decode()).group(1)
        data = dict(username='fresh.registration', email='fresh@example.com', first_name='Ayla', last_name='Aliyeva',
                    password1='River!9Clouds27', password2='River!9Clouds27', csrfmiddlewaretoken=token)
        with patch('account.registration.secrets.randbelow', return_value=123456):
            self.assertEqual(self.client.post(register_url, data).status_code, 302)
        pending_id = self.client.session[SESSION_KEY]
        self.assertEqual(self.client.post(register_url, {
            'action': 'verify', 'registration_id': pending_id, 'code': '123456', 'csrfmiddlewaretoken': token,
        }).status_code, 302)
        user = User.objects.get(username='fresh.registration')
        self.assertTrue(user.is_active)
        self.client.get(self.login_url)
        self.client.cookies[settings.CSRF_COOKIE_NAME] = _get_new_csrf_string()
        fresh = self.prepare()['csrf_token']
        response = self.client.post(self.login_url, {
            'username': user.username, 'password': 'River!9Clouds27', 'csrfmiddlewaretoken': fresh,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.session['_auth_user_id'], str(user.pk))
