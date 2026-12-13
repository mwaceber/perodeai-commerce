from uuid import uuid4

from django.contrib.auth.base_user import AbstractBaseUser
from django.db import models
from django.db.models.functions import Lower
from django.utils.crypto import salted_hmac

from .managers import UserManager


class Principal(models.Model):
    """Existing SQL-managed global identity."""

    id = models.UUIDField(primary_key=True, editable=False)
    status = models.TextField()
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = '"identity"."principals"'

    def __str__(self):
        return str(self.pk)


class User(AbstractBaseUser):
    """Authentication account associated with one existing global identity principal."""

    principal = models.OneToOneField(
        Principal,
        on_delete=models.PROTECT,
        primary_key=True,
        db_column="principal_id",
        related_name="auth_account",
    )
    email = models.EmailField(max_length=254, unique=True)
    is_active = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    objects = UserManager()
    email_verified_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    session_version = models.UUIDField(
        default=uuid4,
        editable=False,
    )
    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["principal"]

    class Meta:
        db_table = '"identity"."auth_users"'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(email=Lower("email")),
                name="auth_users_email_lowercase_check",
            )
        ]

    @property
    def is_staff(self):
        return False

    @property
    def is_superuser(self):
        return False

    def _get_session_auth_hash(self, secret=None):
        return salted_hmac(
            "perodeai.accounts.session.v1",
            f"{self.password}:{self.session_version}",
            secret=secret,
            algorithm="sha256",
        ).hexdigest()

    def __str__(self):
        return str(self.pk)
