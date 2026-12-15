from django.apps import AppConfig


class IntegrityConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.integrity"
    label = "integrity"
    verbose_name = "Commercial Transaction Integrity"
