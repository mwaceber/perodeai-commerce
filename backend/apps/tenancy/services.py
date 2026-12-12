from dataclasses import dataclass
from uuid import UUID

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
