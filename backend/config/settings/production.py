from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import ALLOWED_HOSTS as configured_hosts
from .base import SECRET_KEY as configured_secret
from .database import database_config

DEBUG = False

if not configured_hosts or "*" in configured_hosts:
    raise ImproperlyConfigured("Explicit production allowed hosts are required.")

if (
    len(configured_secret) < 50
    or configured_secret.startswith("replace_")
    or configured_secret.startswith("django-insecure-")
):
    raise ImproperlyConfigured("A strong production secret key is required.")

DATABASES = {"default": database_config(production=True)}
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SECURE_REFERRER_POLICY = "same-origin"
