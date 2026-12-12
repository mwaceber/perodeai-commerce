from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model

from apps.accounts.backends import (
    DisabledAuthenticationBackend,
)
from apps.accounts.models import Principal


def test_principal_is_sql_managed():
    assert Principal._meta.managed is False

    assert Principal._meta.db_table == '"identity"."principals"'


def test_custom_user_has_shared_primary_key():
    user_model = get_user_model()

    assert user_model._meta.pk.name == "principal"

    principal_field = user_model._meta.get_field("principal")

    assert principal_field.one_to_one is True

    assert principal_field.remote_field.model is Principal

    assert principal_field.db_column == "principal_id"


def test_authentication_account_is_inactive_by_default():
    user_model = get_user_model()

    user = user_model(
        principal_id=uuid4(),
        email="day004@example.com",
    )

    assert user.is_active is False


def test_password_is_hashed():
    user_model = get_user_model()

    user = user_model(
        principal_id=uuid4(),
        email="day004@example.com",
    )

    password = "Example-Test-Password-2026!"

    user.set_password(password)

    assert user.password != password

    assert user.check_password(password) is True

    assert user.check_password("incorrect-password") is False


def test_unusable_password():
    user_model = get_user_model()

    user = user_model(
        principal_id=uuid4(),
        email="day004@example.com",
    )

    user.set_unusable_password()

    assert user.has_usable_password() is False


def test_global_superuser_creation_is_disabled():
    user_model = get_user_model()

    with pytest.raises(NotImplementedError):
        user_model.objects.create_superuser(
            email="day004@example.com",
            password="test-password",
        )


def test_authentication_backend_is_disabled():
    backend = DisabledAuthenticationBackend()

    result = backend.authenticate(
        request=None,
        email="day004@example.com",
        password="test-password",
    )

    assert result is None

    assert backend.get_user(uuid4()) is None
