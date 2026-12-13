from .base import *  # noqa : F403
from .database import database_config
from .mail import mail_config

DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver"]
DATABASES = {"default": database_config()}
globals().update(mail_config())
