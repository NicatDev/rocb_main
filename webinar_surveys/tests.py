import re
import sys
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth.models import Permission, User
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .models import SurveyResponse, WebinarSurvey
from .questions import OPTIONS, QUESTIONS, RATING_FIELDS


@override_settings(PUBLIC_SITE_URL='https://rocbeurope.org')
class WebinarSurveyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user(username='manager', is_staff=True)
        cls.manager.user_permissions.add(Permission.objects.get(codename='manage_webinar_surveys'))
        cls.other_staff = User.objects.create_user(username='unassigned-staff', is_staff=True)
        cls.survey = WebinarSurvey.objects.create(
            title='Financial Investigations in Customs', webinar_url='https://example.org/webinar',
        )
        cls.other_survey = WebinarSurvey.objects.create(title='Second webinar')

    def setUp(self):
        self.dashboard = reverse('webinar_dashboard')
        self.public = reverse('webinar_surveys:public', args=[self.survey.pk])
        self.results = reverse('webinar_surveys:results', args=[self.survey.pk])
        self.qr = reverse('webinar_surveys:qr', args=[self.survey.pk])

    def submission(self, url=None, client=None, **overrides):
        page = (client or self.client).get(url or self.public)
        token = re.search(r'name="submission_token" value="([^"]+)"', page.content.decode())[1]
        return {'submission_token': token, **dict.fromkeys(RATING_FIELDS, '5'), **overrides}

    def test_hidden_panel_and_results_require_management_permission(self):
        self.assertEqual(self.dashboard, '/form/webinerform')
        for url in (self.dashboard, self.results, self.qr):
            self.assertTrue(self.client.get(url).url.startswith('/admin/login/?next='))
        self.client.force_login(self.other_staff)
        for url in (self.dashboard, self.results, self.qr):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(self.dashboard, {'title': 'Unauthorized'}).status_code, 403)
        self.assertFalse(WebinarSurvey.objects.filter(title='Unauthorized').exists())
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(self.dashboard), 'Saved surveys')

    def test_create_and_edit_keep_share_link_and_saved_webinar_link(self):
        self.client.force_login(self.manager)
        response = self.client.post(self.dashboard, {'title': 'New session', 'webinar_url': 'https://example.org/recording'})
        self.assertEqual(response.status_code, 302)
        created = WebinarSurvey.objects.get(title='New session')
        self.assertEqual(created.webinar_url, 'https://example.org/recording')
        share_path = reverse('webinar_surveys:public', args=[created.pk])
        share_url = 'https://rocbeurope.org' + share_path
        self.assertContains(self.client.get(response.url), share_url)
        self.assertEqual(self.client.post(response.url, {'title': 'Edited session', 'webinar_url': created.webinar_url}).status_code, 302)
        self.assertContains(self.client.get(response.url), share_url)
        self.assertContains(self.client.get(share_path), 'Edited session')
        self.assertContains(self.client.get(share_path), created.webinar_url)

    def test_only_title_is_required_and_unsafe_webinar_links_are_rejected(self):
        self.client.force_login(self.manager)
        for url in ('javascript:alert(1)', 'http://example.org', 'https://name:password@example.org'):
            self.assertEqual(self.client.post(self.dashboard, {'title': 'Invalid link', 'webinar_url': url}).status_code, 200)
        self.assertFalse(WebinarSurvey.objects.filter(title='Invalid link').exists())
        self.assertEqual(self.client.post(self.dashboard, {'title': 'Title only'}).status_code, 302)

    def test_public_page_renders_exact_bilingual_questions_without_management_links(self):
        for language in ('en', 'ru'):
            page = self.client.get(self.public, {'lang': language})
            self.assertContains(page, f'<html lang="{language}">')
            self.assertContains(page, '<input type="radio"', count=45)
            for text in (*QUESTIONS[language], *OPTIONS[language]):
                self.assertContains(page, text)
            self.assertEqual(page['X-Robots-Tag'], 'noindex, nofollow')
            self.assertEqual(page['Referrer-Policy'], 'same-origin')
            self.assertIn('no-store', page['Cache-Control'])
            self.assertNotContains(page, self.results)

    def test_language_switch_preserves_draft_without_recording_a_response(self):
        result = self.client.post(self.public, {'switch_language': 'ru', 'q1': '4', 'comment': 'Draft comment'})
        self.assertContains(result, 'Нейтральное мнение')
        self.assertContains(result, 'Draft comment')
        self.assertEqual(len(re.findall(r'<input type="radio"[^>]+\bchecked\b', result.content.decode())), 1)
        self.assertFalse(SurveyResponse.objects.exists())

    def test_anonymous_submit_and_network_retry_record_only_one_response(self):
        data = self.submission(comment='Great session')
        first = self.client.post(self.public, data, follow=True)
        self.assertContains(first, 'Your anonymous response has been recorded.')
        self.assertNotIn('sessionid', self.client.cookies)
        self.assertEqual(self.client.post(self.public, data).status_code, 302)
        response = SurveyResponse.objects.get()
        self.assertEqual((response.survey, response.ratings, response.comment), (self.survey, [5] * 9, 'Great session'))

    def test_server_rejects_bad_response_and_preserves_valid_choices(self):
        result = self.client.post(self.public, self.submission(q2='7', comment='x' * 2001))
        self.assertContains(result, 'Select one answer for this statement.', status_code=400)
        self.assertContains(result, 'Keep your comment within 2,000 characters.', status_code=400)
        self.assertEqual(len(re.findall(r'<input type="radio"[^>]+\bchecked\b', result.content.decode())), 8)
        self.assertFalse(SurveyResponse.objects.exists())

    def test_invalid_or_cross_survey_tokens_cannot_record_responses(self):
        for data in (self.submission(submission_token='invalid'), self.submission(
            url=reverse('webinar_surveys:public', args=[self.other_survey.pk]),
        )):
            self.assertEqual(self.client.post(self.public, data).status_code, 400)
        self.assertFalse(SurveyResponse.objects.exists())

    def test_public_submit_requires_csrf_protection(self):
        client = Client(enforce_csrf_checks=True)
        data = self.submission(client=client)
        self.assertEqual(client.post(self.public, data).status_code, 403)
        data['csrfmiddlewaretoken'] = client.cookies['csrftoken'].value
        self.assertEqual(client.post(self.public, data, secure=True, HTTP_ORIGIN='https://testserver').status_code, 302)

    def test_results_count_only_matching_survey_and_escape_comments(self):
        SurveyResponse.objects.create(survey=self.survey, submission_id=uuid4(), ratings=[5] * 9,
                                      comment='<script>alert(1)</script>')
        SurveyResponse.objects.create(survey=self.survey, submission_id=uuid4(), ratings=[3] * 9)
        SurveyResponse.objects.create(survey=self.other_survey, submission_id=uuid4(), ratings=[1] * 9,
                                      comment='Other survey only')
        self.client.force_login(self.manager)
        page = self.client.get(self.results)
        self.assertEqual(page.context['total'], 2)
        self.assertEqual(page.context['ratings'][0]['average'], 4)
        self.assertEqual(page.context['ratings'][0]['options'][4]['percent'], 50)
        self.assertContains(page, '&lt;script&gt;alert(1)&lt;/script&gt;')
        self.assertNotContains(page, 'Other survey only')

    def test_download_returns_a_png_for_the_exact_public_url(self):
        self.client.force_login(self.manager)
        import qrcode
        with patch('qrcode.make', wraps=qrcode.make) as make:
            response = self.client.get(self.qr, HTTP_HOST='testserver')
            image = Image.open(BytesIO(b''.join(response.streaming_content)))
            image.verify()
            self.assertEqual(image.format, 'PNG')
            self.assertEqual(make.call_args.args[0], 'https://rocbeurope.org' + self.public)
        self.assertTrue(response['Content-Disposition'].startswith('attachment;'))
        self.assertEqual(response['Content-Type'], 'image/png')

    def test_only_qr_download_is_unavailable_without_encoder(self):
        self.client.force_login(self.manager)
        with patch.dict(sys.modules, {'qrcode': None}):
            self.assertContains(self.client.get(self.dashboard), 'Saved surveys')
            self.assertContains(self.client.get(self.results), 'Public link')
            self.assertContains(self.client.get(self.public), self.survey.title)
            with self.assertLogs('webinar_surveys.views', level='ERROR'):
                self.assertContains(self.client.get(self.qr), 'copy and share the survey link', status_code=503)
