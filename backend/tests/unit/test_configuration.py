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
