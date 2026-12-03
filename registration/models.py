import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class EmailRegistration(models.Model):
    """Short-lived, browser-bound registration; no User exists before verification."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    username = models.CharField(max_length=150)
    email = models.EmailField()
    password_hash = models.CharField(max_length=128)
    details = models.JSONField(default=dict)
    code_digest = models.CharField(max_length=64, blank=True)
    code_expires_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)
    last_sent_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    send_count = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(default=timezone.now)


class RegistrationRateLimit(models.Model):
    # HMAC keys keep IP addresses and email addresses out of this table.
    key = models.CharField(max_length=64, primary_key=True)
    count = models.PositiveIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)


class VerifiedEmail(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                               related_name='verified_registration_email')
    email = models.EmailField()
    verified_at = models.DateTimeField(default=timezone.now)
