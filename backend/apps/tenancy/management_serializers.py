from rest_framework import serializers

from apps.accounts.security import normalize_email

BUSINESS_ROLES = [
    "admin",
    "manager",
    "staff",
    "analyst",
]


class OnboardingSerializer(serializers.Serializer):
    # Optional to preserve the payload of older idempotent requests. Country is
    # captured with the original registration, never inferred from the currency.
    country_code = serializers.ChoiceField(
        choices=["TZ", "KE", "UG", "RW", "BI", "ZM", "MW", "CD", "US"], required=False
    )
    slug = serializers.RegexField(
        regex=r"^[a-z0-9]+(-[a-z0-9]+)*$",
        min_length=3,
        max_length=80,
    )

    display_name = serializers.CharField(
        max_length=200,
    )

    legal_name = serializers.CharField(
        max_length=250,
        required=False,
        allow_null=True,
        default=None,
    )

    business_type = serializers.ChoiceField(
        choices=[
            "retail",
            "wholesale",
            "services",
            "mixed",
            "other",
        ]
    )

    base_currency = serializers.ChoiceField(
        choices=[
            "TZS",
            "USD",
            "KES",
            "UGX",
            "RWF",
            "BIF",
            "ZMW",
            "MWK",
            "CDF",
        ],
        default="TZS",
    )

    timezone = serializers.CharField(
        max_length=100,
        default="Africa/Dar_es_Salaam",
    )

    branch_name = serializers.CharField(
        max_length=200,
        default="Main Branch",
    )


class OnboardingResultSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    replayed = serializers.BooleanField()


class SettingsInputSerializer(serializers.Serializer):
    language_code = serializers.ChoiceField(
        choices=["en", "sw"],
    )

    week_starts_on = serializers.IntegerField(
        min_value=1,
        max_value=7,
    )

    receipt_footer = serializers.CharField(
        max_length=500,
        allow_blank=True,
    )


class SettingsSerializer(SettingsInputSerializer):
    organization_id = serializers.UUIDField()


class ScopeSerializer(serializers.Serializer):
    role_code = serializers.ChoiceField(
        choices=BUSINESS_ROLES,
    )

    branch_scope = serializers.ChoiceField(
        choices=["all", "assigned"],
    )

    branch_ids = serializers.ListField(
        child=serializers.UUIDField(),
        max_length=100,
        allow_empty=True,
        required=False,
        default=list,
    )

    def validate(self, attrs):
        role = attrs["role_code"]
        scope = attrs["branch_scope"]
        branches = attrs["branch_ids"]

        if role == "admin" and scope != "all":
            raise serializers.ValidationError(
                "Administrators require all-branch access."
            )

        if scope == "all" and branches:
            raise serializers.ValidationError(
                "All-branch scope cannot include assignments."
            )

        if len(branches) != len(set(branches)):
            raise serializers.ValidationError("Duplicate branch assignments.")

        return attrs


class EmployeeInvitationSerializer(ScopeSerializer):
    email = serializers.EmailField(max_length=254)

    def validate_email(self, value):
        return normalize_email(value)


class InvitationResultSerializer(serializers.Serializer):
    invitation_id = serializers.UUIDField()
    status = serializers.CharField()


class InvitationAcceptanceSerializer(serializers.Serializer):
    token = serializers.RegexField(
        regex=r"^[A-Za-z0-9_-]{43}$",
        write_only=True,
    )


class InvitationPreviewSerializer(serializers.Serializer):
    business = serializers.CharField()
    slug = serializers.CharField()
    role = serializers.CharField()
    branch_scope = serializers.ChoiceField(choices=["assigned", "all"])
    branches = serializers.ListField(child=serializers.CharField())


class InvitationAcceptedSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()


class MembershipUpdateSerializer(ScopeSerializer):
    status = serializers.ChoiceField(
        choices=["active", "revoked"],
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)

        if attrs["status"] == "revoked" and attrs["branch_ids"]:
            raise serializers.ValidationError(
                "Revoked memberships cannot retain branches."
            )

        return attrs


class MemberSerializer(serializers.Serializer):
    principal_id = serializers.UUIDField()

    email = serializers.EmailField(
        allow_null=True,
    )

    role_code = serializers.CharField()
    status = serializers.CharField()
    branch_scope = serializers.CharField()

    branch_ids = serializers.ListField(
        child=serializers.UUIDField(),
    )

    created_at = serializers.DateTimeField()


class InvitationReadSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    email = serializers.EmailField()
    role_code = serializers.CharField()
    branch_scope = serializers.CharField()

    branch_ids = serializers.ListField(
        child=serializers.UUIDField(),
    )

    invited_by = serializers.UUIDField()
    status = serializers.CharField()

    created_at = serializers.DateTimeField()
    expires_at = serializers.DateTimeField()

    resolved_at = serializers.DateTimeField(
        allow_null=True,
    )


class BranchCreateSerializer(serializers.Serializer):
    code = serializers.RegexField(
        regex=r"^[A-Z0-9][A-Z0-9_-]{0,31}$",
        max_length=32,
    )

    name = serializers.CharField(
        max_length=200,
    )


class BranchUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(
        max_length=200,
    )

    status = serializers.ChoiceField(
        choices=["active", "inactive"],
    )


class BranchSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()
    status = serializers.CharField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class OwnershipRequestSerializer(serializers.Serializer):
    target_principal_id = serializers.UUIDField()

    password = serializers.CharField(
        max_length=128,
        trim_whitespace=False,
        write_only=True,
    )


class OwnershipResolutionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(
        choices=["accept", "cancel"],
    )

    password = serializers.CharField(
        max_length=128,
        trim_whitespace=False,
        write_only=True,
    )


class OwnershipResultSerializer(serializers.Serializer):
    transfer_id = serializers.UUIDField()


class OwnershipReadSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    from_principal_id = serializers.UUIDField()
    to_principal_id = serializers.UUIDField()
    status = serializers.CharField()
    created_at = serializers.DateTimeField()
    expires_at = serializers.DateTimeField()

    resolved_at = serializers.DateTimeField(
        allow_null=True,
    )


class OrganizationEventSerializer(serializers.Serializer):
    id = serializers.UUIDField()

    actor_principal_id = serializers.UUIDField(
        allow_null=True,
    )

    request_id = serializers.UUIDField(
        allow_null=True,
    )

    event = serializers.CharField()

    entity_id = serializers.UUIDField(
        allow_null=True,
    )

    details = serializers.JSONField()
    occurred_at = serializers.DateTimeField()


class PaginationSerializer(serializers.Serializer):
    limit = serializers.IntegerField(
        min_value=1,
        max_value=100,
        default=50,
    )

    offset = serializers.IntegerField(
        min_value=0,
        max_value=100000,
        default=0,
    )
