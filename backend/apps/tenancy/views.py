from dataclasses import asdict

from drf_spectacular.utils import extend_schema
from rest_framework.response import Response

from apps.accounts.serializers import ErrorSerializer
from apps.accounts.views import NoStoreAPIView

from .serializers import (
    OrganizationDetailsSerializer,
    OrganizationMembershipSerializer,
)
from .services import (
    get_organization_details,
    list_organizations_for_principal,
)


class MyOrganizationsView(NoStoreAPIView):
    @extend_schema(
        operation_id="organization_list_my",
        tags=["Organizations"],
        responses={
            200: OrganizationMembershipSerializer(many=True),
            403: ErrorSerializer,
        },
    )
    def get(self, request):
        organizations = list_organizations_for_principal(
            principal_id=request.user.pk,
        )

        return Response([asdict(organization) for organization in organizations])


class OrganizationDetailsView(NoStoreAPIView):
    @extend_schema(
        operation_id="organization_retrieve",
        tags=["Organizations"],
        responses={
            200: OrganizationDetailsSerializer,
            403: ErrorSerializer,
        },
    )
    def get(
        self,
        request,
        organization_id,
    ):
        organization = get_organization_details(
            principal_id=request.user.pk,
            organization_id=organization_id,
        )

        return Response(asdict(organization))
