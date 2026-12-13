import os

from .base import *  # noqa: F403
from .database import database_config
from .mail import mail_config

DEBUG = False

IS_PRODUCTION = os.environ.get("DEPLOYMENT_ENV") == "production"

DATABASES = {
    "default": database_config(
        operator=True,
        production=IS_PRODUCTION,
    ),
}

globals().update(mail_config(production=IS_PRODUCTION))
