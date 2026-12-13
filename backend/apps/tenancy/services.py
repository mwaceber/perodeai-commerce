from dataclasses import dataclass
from uuid import UUID

from apps.accounts.repository import fetch_all

from .context import TenantAccessDenied, tenant_transaction
from .models import Organization


@dataclass(frozen=True, slots=True)
class OrganizationDetails:
    id: UUID
    slug: str
    display_name: str
    business_type: str
    base_currency: str
    timezone: str
    status: str


def get_organization_details(
    *,
    principal_id: UUID,
    organization_id: UUID,
) -> OrganizationDetails:
    with tenant_transaction(
        principal_id=principal_id,
        organization_id=organization_id,
    ):
        try:
            organization = Organization.objects.get(
                pk=organization_id,
            )

        except Organization.DoesNotExist as exc:
            raise TenantAccessDenied("Organization access denied.") from exc

        return OrganizationDetails(
            id=organization.id,
            slug=organization.slug,
            display_name=organization.display_name,
            business_type=organization.business_type,
            base_currency=organization.base_currency,
            timezone=organization.timezone,
            status=organization.status,
        )


@dataclass(frozen=True, slots=True)
class OrganizationMembership:
    organization_id: UUID
    slug: str
    display_name: str
    role_code: str
    branch_scope: str


def list_organizations_for_principal(
    *,
    principal_id: UUID,
) -> list[OrganizationMembership]:
    if not isinstance(principal_id, UUID):
        raise TypeError("principal_id must be a UUID.")

    rows = fetch_all(
        """
        SELECT *
        FROM tenancy.list_my_organizations(%s)
        """,
        [principal_id],
    )

    return [
        OrganizationMembership(
            organization_id=row[0],
            slug=row[1],
            display_name=row[2],
            role_code=row[3],
            branch_scope=row[4],
        )
        for row in rows
    ]
