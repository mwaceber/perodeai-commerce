import os

from .base import *  # noqa: F403
from .database import database_config

DEBUG = False
DATABASES = {
    "default": database_config(
        migration=True, production=(os.environ.get("DEPLOYMENT_ENV") == "production")
    )
}
