import os
from pathlib import Path

from .database import required_env


def mail_config(*, production=False):
    if production:
        return {
            "EMAIL_BACKEND": ("django.core.mail.backends.smtp.EmailBackend"),
            "EMAIL_HOST": required_env("EMAIL_HOST"),
            "EMAIL_PORT": int(os.environ.get("EMAIL_PORT", "587")),
            "EMAIL_HOST_USER": required_env("EMAIL_HOST_USER"),
            "EMAIL_HOST_PASSWORD": required_env("EMAIL_HOST_PASSWORD"),
            "EMAIL_USE_TLS": True,
            "EMAIL_USE_SSL": False,
            "EMAIL_TIMEOUT": 10,
            "DEFAULT_FROM_EMAIL": required_env("DEFAULT_FROM_EMAIL"),
        }

    return {
        "EMAIL_BACKEND": ("django.core.mail.backends.filebased.EmailBackend"),
        "EMAIL_FILE_PATH": str(Path(__file__).resolve().parents[2] / ".mailbox"),
        "DEFAULT_FROM_EMAIL": ("PerodeAI Commerce <no-reply@example.invalid>"),
    }
