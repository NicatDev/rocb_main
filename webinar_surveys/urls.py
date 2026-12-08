from django.urls import path

from . import views

app_name = 'webinar_surveys'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('results/<uuid:survey_id>/', views.results, name='results'),
    path('results/<uuid:survey_id>/qr.png', views.download_qr, name='qr'),
    path('<uuid:survey_id>/', views.public_survey, name='public'),
]
