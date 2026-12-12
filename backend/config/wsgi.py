import os

from django.core.exceptions import ImproperlyConfigured
from django.core.wsgi import get_wsgi_application

os.environ.setdefault(
    "DJANGO_SETTINGS_MODULE",
    "config.settings.production",
)

if os.environ["DJANGO_SETTINGS_MODULE"] not in {
    "config.settings.development",
    "config.settings.production",
}:
    raise ImproperlyConfigured("The HTTP server requires runtime settings.")

application = get_wsgi_application()
