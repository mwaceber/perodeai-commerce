from django.apps import AppConfig
from django.contrib.auth.signals import user_logged_in


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"

    name = "apps.accounts"

    label = "accounts"

    verbose_name = "Identity and Authentication"

    def ready(self):
        user_logged_in.disconnect(dispatch_uid="update_last_login")
