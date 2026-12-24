from uuid import UUID

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    extend_schema,
    extend_schema_view,
)
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from apps.accounts.serializers import ErrorSerializer
from apps.accounts.views import NoStoreAPIView
from apps.integrity.transactions import strict_validate

from . import administration, onboarding
from . import management_serializers as serializers


def validated(serializer_class, data):
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class ManagementView(NoStoreAPIView):
    parser_classes = [JSONParser]


class OnboardingView(ManagementView):
    @extend_schema(
        operation_id="business_onboarding",
        tags=["Business Onboarding"],
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                type=OpenApiTypes.UUID,
                location=OpenApiParameter.HEADER,
                required=True,
            )
        ],
        request=serializers.OnboardingSerializer,
        responses={
            200: serializers.OnboardingResultSerializer,
            201: serializers.OnboardingResultSerializer,
            400: ErrorSerializer,
            403: ErrorSerializer,
            409: ErrorSerializer,
            429: ErrorSerializer,
        },
    )
    def post(self, request):
        try:
            key = UUID(request.headers.get("Idempotency-Key", ""))
        except (ValueError, TypeError) as exc:
            raise ValidationError(
                {
                    "idempotency_key": ["A valid UUID header is required."],
                }
            ) from exc

        payload = strict_validate(
            serializers.OnboardingSerializer,
            request.data,
        )

        result = onboarding.onboard_business(
            request,
            key,
            payload,
        )

        return Response(
            result,
            status=200 if result["replayed"] else 201,
        )


class OrganizationSettingsView(ManagementView):
    @extend_schema(
        operation_id="organization_settings_read",
        tags=["Organization Settings"],
        responses={
            200: serializers.SettingsSerializer,
            403: ErrorSerializer,
        },
    )
    def get(self, request, organization_id):
        return Response(
            administration.organization_settings(
                request,
                organization_id,
            )
        )

    @extend_schema(
        operation_id="organization_settings_update",
        tags=["Organization Settings"],
        request=serializers.SettingsInputSerializer,
        responses={
            200: serializers.SettingsSerializer,
            400: ErrorSerializer,
            403: ErrorSerializer,
        },
    )
    def put(self, request, organization_id):
        payload = validated(
            serializers.SettingsInputSerializer,
            request.data,
        )

        return Response(
            administration.organization_settings(
                request,
                organization_id,
                payload,
            )
        )


class AdministrativeListView(ManagementView):
    resource = None

    def get(self, request, organization_id):
        pagination = validated(
            serializers.PaginationSerializer,
            request.query_params,
        )

        return Response(
            administration.administrative_read(
                request,
                organization_id,
                self.resource,
                **pagination,
            )
        )


@extend_schema_view(
    get=extend_schema(
        operation_id="organization_members_list",
        tags=["Memberships"],
        parameters=[serializers.PaginationSerializer],
        responses={
            200: serializers.MemberSerializer(many=True),
            403: ErrorSerializer,
        },
    )
)
class MembersView(AdministrativeListView):
    resource = "members"


class MembershipDetailView(ManagementView):
    @extend_schema(
        operation_id="organization_member_update",
        tags=["Memberships"],
        request=serializers.MembershipUpdateSerializer,
        responses={
            204: None,
            400: ErrorSerializer,
            403: ErrorSerializer,
        },
    )
    def put(
        self,
        request,
        organization_id,
        principal_id,
    ):
        payload = validated(
            serializers.MembershipUpdateSerializer,
            request.data,
        )

        administration.update_membership(
            request,
            organization_id,
            principal_id,
            payload,
        )

        return Response(status=204)


@extend_schema_view(
    get=extend_schema(
        operation_id="organization_invitations_list",
        tags=["Invitations"],
        parameters=[serializers.PaginationSerializer],
        responses={
            200: serializers.InvitationReadSerializer(many=True),
            403: ErrorSerializer,
        },
    )
)
class InvitationsView(AdministrativeListView):
    resource = "invitations"

    @extend_schema(
        operation_id="organization_employee_invite",
        tags=["Invitations"],
        request=serializers.EmployeeInvitationSerializer,
        responses={
            201: serializers.InvitationResultSerializer,
            400: ErrorSerializer,
            403: ErrorSerializer,
            409: ErrorSerializer,
            429: ErrorSerializer,
        },
    )
    def post(self, request, organization_id):
        payload = validated(
            serializers.EmployeeInvitationSerializer,
            request.data,
        )

        result = onboarding.invite_employee(
            request,
            organization_id,
            payload,
        )

        return Response(result, status=201)


class InvitationPreviewView(ManagementView):
    @extend_schema(
        operation_id="employee_invitation_preview",
        tags=["Invitations"],
        request=serializers.InvitationAcceptanceSerializer,
        responses={
            200: serializers.InvitationPreviewSerializer,
            400: ErrorSerializer,
            403: ErrorSerializer,
            429: ErrorSerializer,
        },
    )
    def post(self, request):
        payload = strict_validate(
            serializers.InvitationAcceptanceSerializer, request.data
        )
        return Response(
            onboarding.preview_employee_invitation(request, payload["token"])
        )


class InvitationAcceptanceView(ManagementView):
    @extend_schema(
        operation_id="employee_invitation_accept",
        tags=["Invitations"],
        request=serializers.InvitationAcceptanceSerializer,
        responses={
            201: serializers.InvitationAcceptedSerializer,
            400: ErrorSerializer,
            403: ErrorSerializer,
            409: ErrorSerializer,
            429: ErrorSerializer,
        },
    )
    def post(self, request):
        payload = strict_validate(
            serializers.InvitationAcceptanceSerializer,
            request.data,
        )

        return Response(
            onboarding.accept_employee_invitation(
                request,
                payload["token"],
            ),
            status=201,
        )


class InvitationCancellationView(ManagementView):
    @extend_schema(
        operation_id="employee_invitation_cancel",
        tags=["Invitations"],
        request=None,
        responses={
            204: None,
            403: ErrorSerializer,
        },
    )
    def post(
        self,
        request,
        organization_id,
        invitation_id,
    ):
        onboarding.cancel_employee_invitation(
            request,
            organization_id,
            invitation_id,
        )

        return Response(status=204)


class BranchesView(ManagementView):
    @extend_schema(
        operation_id="organization_branches_list",
        tags=["Branches"],
        parameters=[serializers.PaginationSerializer],
        responses={
            200: serializers.BranchSerializer(many=True),
            403: ErrorSerializer,
        },
    )
    def get(self, request, organization_id):
        pagination = validated(
            serializers.PaginationSerializer,
            request.query_params,
        )

        return Response(
            administration.list_branches(
                request,
                organization_id,
                **pagination,
            )
        )

    @extend_schema(
        operation_id="organization_branch_create",
        tags=["Branches"],
        request=serializers.BranchCreateSerializer,
        responses={
            201: serializers.BranchSerializer,
            400: ErrorSerializer,
            403: ErrorSerializer,
            409: ErrorSerializer,
        },
    )
    def post(self, request, organization_id):
        payload = validated(
            serializers.BranchCreateSerializer,
            request.data,
        )

        return Response(
            administration.create_branch(
                request,
                organization_id,
                payload,
            ),
            status=201,
        )


class BranchDetailView(ManagementView):
    @extend_schema(
        operation_id="organization_branch_update",
        tags=["Branches"],
        request=serializers.BranchUpdateSerializer,
        responses={
            200: serializers.BranchSerializer,
            400: ErrorSerializer,
            403: ErrorSerializer,
            404: ErrorSerializer,
        },
    )
    def put(
        self,
        request,
        organization_id,
        branch_id,
    ):
        payload = validated(
            serializers.BranchUpdateSerializer,
            request.data,
        )

        return Response(
            administration.update_branch(
                request,
                organization_id,
                branch_id,
                payload,
            )
        )


@extend_schema_view(
    get=extend_schema(
        operation_id="ownership_transfers_list",
        tags=["Ownership"],
        parameters=[serializers.PaginationSerializer],
        responses={
            200: serializers.OwnershipReadSerializer(many=True),
            403: ErrorSerializer,
        },
    )
)
class OwnershipTransfersView(AdministrativeListView):
    resource = "transfers"

    @extend_schema(
        operation_id="ownership_transfer_request",
        tags=["Ownership"],
        request=serializers.OwnershipRequestSerializer,
        responses={
            201: serializers.OwnershipResultSerializer,
            400: ErrorSerializer,
            403: ErrorSerializer,
            409: ErrorSerializer,
            429: ErrorSerializer,
        },
    )
    def post(self, request, organization_id):
        payload = validated(
            serializers.OwnershipRequestSerializer,
            request.data,
        )

        return Response(
            administration.ownership_transfer(
                request,
                organization_id,
                action="request",
                target_id=payload["target_principal_id"],
                password=payload["password"],
            ),
            status=201,
        )


class OwnershipResolutionView(ManagementView):
    @extend_schema(
        operation_id="ownership_transfer_resolve",
        tags=["Ownership"],
        request=serializers.OwnershipResolutionSerializer,
        responses={
            200: serializers.OwnershipResultSerializer,
            400: ErrorSerializer,
            403: ErrorSerializer,
            429: ErrorSerializer,
        },
    )
    def post(
        self,
        request,
        organization_id,
        transfer_id,
    ):
        payload = validated(
            serializers.OwnershipResolutionSerializer,
            request.data,
        )

        return Response(
            administration.ownership_transfer(
                request,
                organization_id,
                transfer_id=transfer_id,
                **payload,
            )
        )


@extend_schema_view(
    get=extend_schema(
        operation_id="organization_audit_events_list",
        tags=["Governance"],
        parameters=[serializers.PaginationSerializer],
        responses={
            200: serializers.OrganizationEventSerializer(many=True),
            403: ErrorSerializer,
        },
    )
)
class OrganizationEventsView(AdministrativeListView):
    resource = "events"
