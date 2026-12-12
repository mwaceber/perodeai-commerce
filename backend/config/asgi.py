import os

from django.core.asgi import get_asgi_application
from django.core.exceptions import ImproperlyConfigured

os.environ.setdefault(
    "DJANGO_SETTINGS_MODULE",
    "config.settings.production",
)

if os.environ["DJANGO_SETTINGS_MODULE"] not in {
    "config.settings.development",
    "config.settings.production",
}:
    raise ImproperlyConfigured("The HTTP server requires runtime settings.")

application = get_asgi_application()
