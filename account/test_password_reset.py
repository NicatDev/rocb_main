import re
from urllib.parse import urlsplit

from django.contrib.auth.models import User
from django.core import mail
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import translation


class PasswordResetTests(TestCase):
    def setUp(self):
        language = translation.override('en')
        language.__enter__()
        self.addCleanup(language.__exit__, None, None, None)
        self.user = User.objects.create_user(username='member', email='member@example.com', password='River!9Clouds27')

    def test_password_reset_replaces_password_and_consumes_email_link(self):
        client = Client(enforce_csrf_checks=True)
        request_url = reverse('password_reset')
        page = client.get(request_url)
        self.assertIn('no-store', page['Cache-Control'])
        csrf = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.content.decode())[1]
        response = client.post(request_url, {'email': 'MEMBER@example.com', 'csrfmiddlewaretoken': csrf})
        self.assertRedirects(response, reverse('password_reset_done'))
        self.assertEqual(len(mail.outbox), 1)
        link = next(line for line in mail.outbox[0].body.splitlines() if line.startswith('https://'))
        reset_path = urlsplit(link).path
        confirmation = client.get(reset_path)
        self.assertEqual(confirmation.status_code, 302)
        self.assertEqual(confirmation['Referrer-Policy'], 'no-referrer')
        self.assertTrue(confirmation.url.endswith('/set-password/'))
        response = client.post(confirmation.url, {
            'new_password1': 'Sunrise!84Travel', 'new_password2': 'Sunrise!84Travel',
            'csrfmiddlewaretoken': csrf,
        })
        self.assertRedirects(response, reverse('password_reset_complete'))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('Sunrise!84Travel'))
        self.assertContains(client.get(reset_path), 'This link is no longer valid')

    def test_unknown_and_shared_addresses_show_the_same_confirmation(self):
        request_url = reverse('password_reset')
        unknown = self.client.post(request_url, {'email': 'unknown@example.com'})
        User.objects.create_user(username='other', email='MEMBER@example.com', password='River!9Clouds27')
        duplicate = self.client.post(request_url, {'email': self.user.email})
        self.assertEqual(unknown.url, duplicate.url)
        self.assertEqual(len(mail.outbox), 0)

    def test_login_accepts_email_without_changing_the_username(self):
        login = self.client.post(reverse('login'), {'username': 'MEMBER@example.com', 'password': 'River!9Clouds27'})
        self.assertRedirects(login, reverse('home'), fetch_redirect_response=False)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.user.pk))
