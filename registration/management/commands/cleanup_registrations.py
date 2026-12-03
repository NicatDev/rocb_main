from django.core.management.base import BaseCommand
from django.utils import timezone

from registration.models import EmailRegistration, RegistrationRateLimit


class Command(BaseCommand):
    help = 'Delete expired registration drafts and expired registration rate-limit buckets.'

    def handle(self, *args, **options):
        now = timezone.now()
        drafts, _ = EmailRegistration.objects.filter(expires_at__lte=now).delete()
        limits, _ = RegistrationRateLimit.objects.filter(expires_at__lte=now).delete()
        self.stdout.write(f'Removed {drafts} expired drafts and {limits} expired limits.')
