from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import ALLOWED_HOSTS as configured_hosts
from .base import SECRET_KEY as configured_secret
from .database import database_config
from .integrations import factor_key, hsts_seconds, validate_collections
from .mail import mail_config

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
SECURE_HSTS_SECONDS = hsts_seconds()
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SECURE_REFERRER_POLICY = "same-origin"
SESSION_COOKIE_NAME = "__Host-perodeai_session"
CSRF_COOKIE_NAME = "__Host-perodeai_csrf"
SESSION_COOKIE_DOMAIN = None
CSRF_COOKIE_DOMAIN = None
SESSION_COOKIE_PATH = "/"
CSRF_COOKIE_PATH = "/"
globals().update(mail_config(production=True))

validate_collections()
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_HTTPONLY = True
DATA_UPLOAD_MAX_MEMORY_SIZE = 512 * 1024

AUTH_FACTOR_REQUIRED = True
AUTH_FACTOR_KEY = factor_key()
