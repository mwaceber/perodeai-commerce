import os

from django.core.exceptions import ImproperlyConfigured


def required_env(name: str) -> str:
    value = os.environ.get(name)

    if not value or not value.strip():
        raise ImproperlyConfigured(f"Required environment variable missing: {name}")

    return value


def database_config(
    *, migration: bool = False, production: bool = False, operator: bool = False
) -> dict:
    if migration and operator:
        raise ImproperlyConfigured(
            "Migration and operator authorities are mutually exclusive."
        )
    sslmode = os.environ.get("DB_SSLMODE", "verify-full" if production else "disable")
    if production and sslmode != "verify-full":
        raise ImproperlyConfigured(
            "Production database connections require verify-full TLS."
        )

    options = {
        "connect_timeout": 5,
        "sslmode": sslmode,
        "application_name": (
            "perodeai_migrations" if migration else "perodeai_backend"
        ),
    }

    if sslmode == "verify-full":
        options["sslrootcert"] = required_env("DB_SSLROOTCERT")

    if migration:
        options["options"] = "-c role=perodeai_owner -c search_path=platform"
    else:
        options["options"] = (
            "-c search_path=platform "
            "-c statement_timeout=5000 "
            "-c lock_timeout=2000 "
            "-c idle_in_transaction_session_timeout=15000 "
        )

    if operator:
        options["application_name"] = "perodeai-operator"
        options["options"] = "-c search_path=pg_catalog"

    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": required_env("DB_NAME"),
        "USER": (
            "perodeai_migrator"
            if migration
            else ("perodeai_tenant_operator" if operator else "perodeai_app")
        ),
        "PASSWORD": required_env("DB_PASSWORD"),
        "HOST": required_env("DB_HOST"),
        "PORT": os.environ.get("DB_PORT", "5432"),
        "CONN_MAX_AGE": 0,
        "CONN_HEALTH_CHECKS": True,
        "ATOMIC_REQUESTS": False,
        "OPTIONS": options,
    }
