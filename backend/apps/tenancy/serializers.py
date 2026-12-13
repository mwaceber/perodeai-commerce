from rest_framework import serializers


class OrganizationMembershipSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()

    slug = serializers.CharField()

    display_name = serializers.CharField()

    role_code = serializers.CharField()

    branch_scope = serializers.CharField()


class OrganizationDetailsSerializer(serializers.Serializer):
    id = serializers.UUIDField()

    slug = serializers.CharField()

    display_name = serializers.CharField()

    business_type = serializers.CharField()

    base_currency = serializers.CharField()

    timezone = serializers.CharField()

    status = serializers.CharField()
