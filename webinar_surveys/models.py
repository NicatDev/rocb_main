import uuid

from django.db import models


class WebinarSurvey(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=240)
    webinar_url = models.URLField(max_length=2048, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at', 'id')
        permissions = [('manage_webinar_surveys', 'Can manage webinar surveys and view results')]

    def __str__(self):
        return self.title


class SurveyResponse(models.Model):
    survey = models.ForeignKey(WebinarSurvey, related_name='responses', on_delete=models.CASCADE)
    submission_id = models.UUIDField(unique=True, editable=False)
    ratings = models.JSONField()
    comment = models.TextField(max_length=2000, blank=True)

    class Meta:
        ordering = ('-id',)
