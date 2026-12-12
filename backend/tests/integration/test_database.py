from uuid import uuid4

import pytest
from django.db import connection
from django.test import Client

from apps.tenancy.context import (
    TenantAccessDenied,
    tenant_transaction,
)
from apps.tenancy.models import Organization

pytestmark = pytest.mark.integration


def test_database_runtime_authority():
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT session_user, current_user
            """
        )

        session_user, current_user = cursor.fetchone()

    assert session_user == "perodeai_app"

    assert current_user == "perodeai_app"


def test_runtime_has_no_schema_creation_authority():
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                has_schema_privilege(
                    current_user,
                    'platform',
                    'CREATE'
                ),

                pg_has_role(
                    current_user,
                    'perodeai_owner',
                    'MEMBER'
                )
            """
        )

        can_create, has_owner_role = cursor.fetchone()

    assert can_create is False

    assert has_owner_role is False


def test_authentication_table_has_restricted_access():
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                has_table_privilege(
                    current_user,
                    'identity.auth_users',
                    'SELECT'
                ),

                has_table_privilege(
                    current_user,
                    'identity.auth_users',
                    'INSERT'
                ),

                has_table_privilege(
                    current_user,
                    'platform.django_migrations',
                    'SELECT'
                )
            """
        )

        can_read, can_insert, can_read_history = cursor.fetchone()

    assert can_read is False

    assert can_insert is False

    assert can_read_history is True


def test_authentication_principal_foreign_key():
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT EXISTS (
                SELECT 1
                FROM pg_constraint
                WHERE contype = 'f'
                  AND conrelid =
                    'identity.auth_users'::regclass
                  AND confrelid =
                    'identity.principals'::regclass
            )
            """
        )

        foreign_key_exists = cursor.fetchone()[0]

    assert foreign_key_exists is True


def test_no_tenant_context_means_no_organization_data():
    assert Organization.objects.exists() is False


def test_invalid_tenant_membership_is_rejected():
    with pytest.raises(TenantAccessDenied):
        with tenant_transaction(
            principal_id=uuid4(),
            organization_id=uuid4(),
        ):
            pytest.fail("Unauthorized tenant context accepted.")


def test_failed_context_leaves_no_transaction_state():
    with pytest.raises(TenantAccessDenied):
        with tenant_transaction(
            principal_id=uuid4(),
            organization_id=uuid4(),
        ):
            pytest.fail("Unauthorized transaction.")

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                tenancy.current_principal_id(),
                tenancy.current_organization_id()
            """
        )

        result = cursor.fetchone()

    assert result == (None, None)

    assert connection.in_atomic_block is False


def test_actual_database_readiness():
    response = Client().get("/api/v1/health/ready/")

    assert response.status_code == 200
