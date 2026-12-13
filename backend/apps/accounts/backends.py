from uuid import UUID

from django.contrib.auth.backends import BaseBackend
from django.contrib.auth.hashers import check_password

from . import repository
from .security import (
    dummy_password_hash,
    normalize_email,
)


class DisabledAuthenticationBackend(BaseBackend):
    """Historical Day 004 backend."""

    def authenticate(self, request, **credentials):
        return None

    def get_user(self, user_id):
        return None


class PerodeAIAuthenticationBackend(BaseBackend):
    def authenticate(
        self,
        request,
        username=None,
        password=None,
        email=None,
        **kwargs,
    ):
        identifier = email or username

        if (
            not isinstance(identifier, str)
            or not isinstance(password, str)
            or not 1 <= len(password) <= 128
        ):
            return None

        user = repository.lookup_account(email=normalize_email(identifier))

        encoded = user.password if user is not None else dummy_password_hash()

        password_matches = check_password(
            password,
            encoded,
        )

        if user is None or not password_matches:
            return None

        return user

    def get_user(self, user_id):
        try:
            principal_id = UUID(str(user_id))

        except (TypeError, ValueError, AttributeError):
            return None

        return repository.lookup_account(principal_id=principal_id)
