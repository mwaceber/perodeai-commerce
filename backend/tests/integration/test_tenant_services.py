import os
from uuid import UUID

import pytest
from django.db import connection

from apps.tenancy.context import (
    TenantAccessDenied,
    TenantContextError,
    tenant_transaction,
)
from apps.tenancy.models import Organization
from apps.tenancy.services import get_organization_details

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("CI_TENANT_FIXTURES") != "1",
        reason="Requires disposable CI tenant fixtures.",
    ),
]


PRINCIPAL_A = UUID("10000000-0000-4000-8000-000000000011")

PRINCIPAL_B = UUID("10000000-0000-4000-8000-000000000012")

ORGANIZATION_A = UUID("20000000-0000-4000-8000-000000000011")

ORGANIZATION_B = UUID("20000000-0000-4000-8000-000000000012")


def test_authorized_organization_service():
    details = get_organization_details(
        principal_id=PRINCIPAL_A,
        organization_id=ORGANIZATION_A,
    )

    assert details.id == ORGANIZATION_A

    assert details.display_name == "CI Organization Alpha"

    assert details.base_currency == "TZS"


def test_cross_tenant_service_access_denied():
    with pytest.raises(TenantAccessDenied):
        get_organization_details(
            principal_id=PRINCIPAL_A,
            organization_id=ORGANIZATION_B,
        )


def test_orm_queries_are_filtered_by_rls():
    with tenant_transaction(
        principal_id=PRINCIPAL_A,
        organization_id=ORGANIZATION_A,
    ):
        assert Organization.objects.count() == 1

        assert Organization.objects.filter(
            pk=ORGANIZATION_A,
        ).exists()

        assert not Organization.objects.filter(
            pk=ORGANIZATION_B,
        ).exists()


def test_context_is_cleared_after_commit():
    with tenant_transaction(
        principal_id=PRINCIPAL_A,
        organization_id=ORGANIZATION_A,
    ):
        assert Organization.objects.exists()

    assert not Organization.objects.exists()


def test_context_is_cleared_after_rollback():
    with pytest.raises(RuntimeError):
        with tenant_transaction(
            principal_id=PRINCIPAL_A,
            organization_id=ORGANIZATION_A,
        ):
            assert Organization.objects.exists()

            raise RuntimeError("Intentional transaction rollback.")

    assert not Organization.objects.exists()


def test_sequential_tenant_requests():
    connection.ensure_connection()

    first = get_organization_details(
        principal_id=PRINCIPAL_A,
        organization_id=ORGANIZATION_A,
    )

    second = get_organization_details(
        principal_id=PRINCIPAL_B,
        organization_id=ORGANIZATION_B,
    )

    assert first.id == ORGANIZATION_A

    assert second.id == ORGANIZATION_B

    assert not Organization.objects.exists()


def test_nested_tenant_context_is_rejected():
    with tenant_transaction(
        principal_id=PRINCIPAL_A,
        organization_id=ORGANIZATION_A,
    ):
        with pytest.raises(TenantContextError):
            with tenant_transaction(
                principal_id=PRINCIPAL_B,
                organization_id=ORGANIZATION_B,
            ):
                pytest.fail("Nested tenant context accepted.")
