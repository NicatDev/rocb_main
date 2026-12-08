import logging
from functools import wraps
from io import BytesIO
from uuid import UUID, uuid4

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.core import signing
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import FileResponse, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_safe

from .forms import ResponseForm, WebinarForm
from .models import SurveyResponse, WebinarSurvey
from .questions import COPY, OPTIONS, QUESTIONS, RATING_FIELDS

TOKEN_SALT = 'webinar-survey-form'
logger = logging.getLogger(__name__)


def survey_page(view):
    @never_cache
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        response['X-Robots-Tag'] = 'noindex, nofollow'
        response['Referrer-Policy'] = 'same-origin'
        return response
    return wrapped


def manager_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), reverse('admin:login'))
        if not request.user.is_staff or not request.user.has_perm('webinar_surveys.manage_webinar_surveys'):
            return HttpResponseForbidden('You do not have access to manage webinar surveys.')
        return view(request, *args, **kwargs)
    return wrapped


def public_url(survey):
    return settings.PUBLIC_SITE_URL + reverse('webinar_surveys:public', args=[survey.pk])


@survey_page
@manager_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def dashboard(request):
    form = WebinarForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        return redirect('webinar_surveys:results', survey_id=form.save().pk)
    surveys = WebinarSurvey.objects.annotate(response_count=Count('responses')).order_by('-created_at', 'id')
    return render(request, 'webinar_surveys/dashboard.html', {
        'form': form,
        'surveys': Paginator(surveys, 20).get_page(request.GET.get('page')),
    })


def rating_summary(survey):
    counts = [[0] * 5 for _ in RATING_FIELDS]
    total = 0
    for ratings in survey.responses.values_list('ratings', flat=True).order_by().iterator():
        total += 1
        for index, value in enumerate(ratings):
            counts[index][value - 1] += 1
    rows = []
    for number, (question, values) in enumerate(zip(QUESTIONS['en'], counts), 1):
        rows.append({
            'number': number,
            'question': question,
            'average': sum(index * count for index, count in enumerate(values, 1)) / total if total else None,
            'options': [
                {'label': label, 'count': count, 'percent': round(100 * count / total) if total else 0}
                for label, count in zip(OPTIONS['en'], values)
            ],
        })
    return total, rows


@survey_page
@manager_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def results(request, survey_id):
    survey = get_object_or_404(WebinarSurvey, pk=survey_id)
    form = WebinarForm(request.POST if request.method == 'POST' else None, instance=survey)
    if request.method == 'POST' and form.is_valid():
        form.save()
        return redirect('webinar_surveys:results', survey_id=survey_id)
    total, ratings = rating_summary(survey)
    comments = survey.responses.exclude(comment='').values_list('comment', flat=True)
    return render(request, 'webinar_surveys/results.html', {
        'survey': survey, 'share_url': public_url(survey), 'total': total, 'ratings': ratings,
        'comments': Paginator(comments, 20).get_page(request.GET.get('comments')),
        'form': form,
    })


@survey_page
@manager_required
@require_safe
def download_qr(request, survey_id):
    survey = get_object_or_404(WebinarSurvey, pk=survey_id)
    try:
        # Keep site startup and migrations independent of the QR encoder.
        import qrcode
        from qrcode.image.pil import PilImage
    except ImportError:
        logger.exception('QR encoder unavailable in the website Python environment')
        return HttpResponse(
            'QR download is temporarily unavailable. You can still copy and share the survey link.',
            status=503, content_type='text/plain; charset=utf-8',
        )
    image = qrcode.make(public_url(survey), image_factory=PilImage, box_size=10, border=4)
    png = BytesIO()
    image.save(png, format='PNG')
    png.seek(0)
    return FileResponse(png, as_attachment=True, filename=f'webinar-survey-{survey_id}.png', content_type='image/png')


@survey_page
@require_http_methods(['GET', 'HEAD', 'POST'])
@sensitive_post_parameters('comment', 'submission_token')
def public_survey(request, survey_id):
    survey = get_object_or_404(WebinarSurvey, pk=survey_id)
    language = 'ru' if request.GET.get('lang') == 'ru' else 'en'
    form = ResponseForm(request.POST if request.method == 'POST' else None, language=language)
    signed = signing.dumps({'survey': str(survey_id), 'submission': str(uuid4())}, salt=TOKEN_SALT)
    if request.method == 'POST':
        selected_language = request.POST.get('switch_language')
        if selected_language in COPY:
            language = selected_language
            initial = {name: request.POST.get(name, '') for name in RATING_FIELDS}
            initial['comment'] = request.POST.get('comment', '')[:2000]
            form = ResponseForm(initial=initial, language=language)
        else:
            return accept_response(request, survey, form, language, signed)
    return render_public(request, survey, form, language, signed)


def accept_response(request, survey, form, language, signed):
    try:
        token = request.POST.get('submission_token', '')
        payload = signing.loads(token, salt=TOKEN_SALT, max_age=86400)
        if payload['survey'] != str(survey.pk):
            raise signing.BadSignature
        submission_id = UUID(payload['submission'])
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        return render_public(request, survey, form, language, signed, COPY[language]['expired'])
    if not form.is_valid():
        return render_public(request, survey, form, language, token, COPY[language]['errors'])
    SurveyResponse.objects.get_or_create(
        submission_id=submission_id,
        defaults={
            'survey': survey,
            'ratings': [form.cleaned_data[name] for name in RATING_FIELDS],
            'comment': form.cleaned_data['comment'],
        },
    )
    return redirect(f"{reverse('webinar_surveys:public', args=[survey.pk])}?lang={language}&submitted=1")


def render_public(request, survey, form, language, signed, error=''):
    return render(request, 'webinar_surveys/public.html', {
        'survey': survey, 'language': language, 'copy': COPY[language], 'form': form,
        'submission_token': signed, 'error': error,
        'submitted': request.method in ('GET', 'HEAD') and request.GET.get('submitted') == '1',
    }, status=400 if error else 200)
