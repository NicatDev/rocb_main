"""Isolated tests: never connect to production databases or SMTP."""
from .settings import *  # noqa: F403,F401

SECRET_KEY = 'registration-tests-only-not-for-production'
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
# Existing project apps have no committed migrations. Sync only those apps in tests;
# the new registration app exercises its real migration alongside Django auth.
MIGRATION_MODULES = {app: None for app in (
    'oneapp', 'about', 'contact', 'region', 'account', 'analytics', 'publicity', 'etraining',
)}
