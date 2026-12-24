import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from config.settings.database import database_config


def test_custom_authentication_model():
    assert settings.AUTH_USER_MODEL == "accounts.User"


def test_runtime_database_role():
    database = settings.DATABASES["default"]

    assert database["USER"] == "perodeai_app"

    assert "assume_role" not in database["OPTIONS"]

    assert database["ATOMIC_REQUESTS"] is False


def test_runtime_connection_lifetime():
    database = settings.DATABASES["default"]

    assert database["CONN_MAX_AGE"] == 0


def test_migration_database_role():
    database = database_config(migration=True)

    assert database["USER"] == "perodeai_migrator"

    assert database["OPTIONS"]["options"] == (
        "-c role=perodeai_owner -c search_path=platform"
    )


def test_production_requires_verified_database_tls(
    monkeypatch,
):
    monkeypatch.setenv(
        "DB_SSLMODE",
        "disable",
    )

    with pytest.raises(ImproperlyConfigured):
        database_config(production=True)


def test_missing_database_password_fails_closed(
    monkeypatch,
):
    monkeypatch.delenv(
        "DB_PASSWORD",
        raising=False,
    )

    with pytest.raises(ImproperlyConfigured):
        database_config()


def test_default_api_permissions():
    assert (
        "rest_framework.permissions.IsAuthenticated"
        in settings.REST_FRAMEWORK["DEFAULT_PERMISSION_CLASSES"]
    )


def test_live_collection_configuration_fails_closed(monkeypatch):
    from uuid import uuid4

    from django.core.exceptions import ImproperlyConfigured

    from config.settings.integrations import validate_collections

    monkeypatch.setenv("DEPLOYMENT_ENV", "production")
    monkeypatch.setenv("CLICKPESA_ENABLED", "1")
    monkeypatch.setenv("CLICKPESA_ORGANIZATION", str(uuid4()))
    monkeypatch.setenv("CLICKPESA_CLIENT_ID", "test")
    monkeypatch.delenv("CLICKPESA_API_KEY", raising=False)
    with pytest.raises(ImproperlyConfigured):
        validate_collections()
    monkeypatch.setenv("CLICKPESA_API_KEY", uuid4().hex)
    validate_collections()
    monkeypatch.setenv("CLICKPESA_CLIENT_ID", "test\ninvalid")
    with pytest.raises(ImproperlyConfigured):
        validate_collections()
    monkeypatch.setenv("CLICKPESA_ENABLED", "0")
    validate_collections()


@pytest.mark.parametrize("environment", ["staging", "development", ""])
def test_nonproduction_blocks_live_collection_before_network(monkeypatch, environment):
    from apps.integrity.transactions import CommercialUnavailable
    from apps.portal import billpay
    from config.settings.integrations import validate_collections

    monkeypatch.setenv("DEPLOYMENT_ENV", environment)
    monkeypatch.setenv("CLICKPESA_ENABLED", "1")
    monkeypatch.setenv("DJANGO_SETTINGS_MODULE", "config.settings.production")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(
        billpay, "HTTPSConnection", lambda *a, **k: pytest.fail("Unexpected connection")
    )
    with pytest.raises(ImproperlyConfigured, match="explicit production"):
        validate_collections()
    with pytest.raises(CommercialUnavailable):
        billpay.call("POST", "generate-token", {})


def test_hsts_rollout_is_explicit_and_bounded(monkeypatch):
    from config.settings.integrations import hsts_seconds

    monkeypatch.delenv("DJANGO_HSTS_SECONDS", raising=False)
    assert hsts_seconds() == 0
    monkeypatch.setenv("DJANGO_HSTS_SECONDS", "3600")
    assert hsts_seconds() == 3600
    for invalid in ("", "true", "-1", "31536001", "1.5"):
        monkeypatch.setenv("DJANGO_HSTS_SECONDS", invalid)
        with pytest.raises(ImproperlyConfigured):
            hsts_seconds()


def test_dedicated_factor_key_required(monkeypatch):
    from cryptography.fernet import Fernet

    from config.settings.integrations import factor_key

    monkeypatch.delenv("DJANGO_FACTOR_KEY", raising=False)
    with pytest.raises(ImproperlyConfigured):
        factor_key()
    monkeypatch.setenv("DJANGO_FACTOR_KEY", "invalid")
    with pytest.raises(ImproperlyConfigured):
        factor_key()
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("DJANGO_FACTOR_KEY", key)
    assert factor_key() == key
    monkeypatch.setenv("DJANGO_SECRET_KEY", key)
    with pytest.raises(ImproperlyConfigured):
        factor_key()
