from uuid import uuid4

from django.test import Client

from apps.tenancy.management_serializers import (
    BranchCreateSerializer,
    EmployeeInvitationSerializer,
    MembershipUpdateSerializer,
    OnboardingSerializer,
    PaginationSerializer,
    SettingsInputSerializer,
)


def business_payload():
    return {
        "slug": "test-business",
        "display_name": "Test Business",
        "business_type": "retail",
    }


def test_business_default_configuration():
    serializer = OnboardingSerializer(
        data=business_payload(),
    )

    assert serializer.is_valid(), serializer.errors

    assert serializer.validated_data["base_currency"] == "TZS"

    assert serializer.validated_data["timezone"] == "Africa/Dar_es_Salaam"


def test_invalid_business_slug():
    payload = business_payload()
    payload["slug"] = "Invalid Business!"

    serializer = OnboardingSerializer(data=payload)

    assert not serializer.is_valid()


def test_unsupported_currency():
    payload = business_payload()
    payload["base_currency"] = "XXX"

    serializer = OnboardingSerializer(data=payload)

    assert not serializer.is_valid()


def test_employee_email_normalization():
    serializer = EmployeeInvitationSerializer(
        data={
            "email": "Employee@Example.com",
            "role_code": "staff",
            "branch_scope": "all",
        }
    )

    assert serializer.is_valid(), serializer.errors

    assert serializer.validated_data["email"] == "employee@example.com"


def test_owner_cannot_be_invited():
    serializer = EmployeeInvitationSerializer(
        data={
            "email": "employee@example.com",
            "role_code": "owner",
            "branch_scope": "all",
        }
    )

    assert not serializer.is_valid()


def test_admin_requires_all_branch_scope():
    serializer = EmployeeInvitationSerializer(
        data={
            "email": "employee@example.com",
            "role_code": "admin",
            "branch_scope": "assigned",
        }
    )

    assert not serializer.is_valid()


def test_duplicate_branch_assignments():
    branch_id = str(uuid4())

    serializer = EmployeeInvitationSerializer(
        data={
            "email": "employee@example.com",
            "role_code": "staff",
            "branch_scope": "assigned",
            "branch_ids": [branch_id, branch_id],
        }
    )

    assert not serializer.is_valid()


def test_revoked_member_cannot_keep_assignments():
    serializer = MembershipUpdateSerializer(
        data={
            "role_code": "manager",
            "status": "revoked",
            "branch_scope": "assigned",
            "branch_ids": [str(uuid4())],
        }
    )

    assert not serializer.is_valid()


def test_invalid_branch_code():
    serializer = BranchCreateSerializer(
        data={
            "code": "invalid code",
            "name": "Test Branch",
        }
    )

    assert not serializer.is_valid()


def test_invalid_reporting_week_start():
    serializer = SettingsInputSerializer(
        data={
            "language_code": "sw",
            "week_starts_on": 8,
            "receipt_footer": "",
        }
    )

    assert not serializer.is_valid()


def test_pagination_is_bounded():
    serializer = PaginationSerializer(
        data={"limit": 1000},
    )

    assert not serializer.is_valid()


def test_anonymous_business_onboarding_denied():
    response = Client().post(
        "/api/v1/organizations/onboard/",
        data=business_payload(),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=str(uuid4()),
    )

    assert response.status_code == 403


def test_anonymous_administrative_read_denied():
    response = Client().get(f"/api/v1/organizations/{uuid4()}/members/")

    assert response.status_code == 403
