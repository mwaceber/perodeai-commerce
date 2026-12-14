from rest_framework import serializers

from apps.tenancy.management_serializers import (
    PaginationSerializer,
)

LIFECYCLE_STATES = [
    "draft",
    "active",
    "inactive",
    "archived",
]

UNIT_CODES = [
    "EA",
    "DOZ",
    "G",
    "KG",
    "MG",
    "ML",
    "L",
    "MM",
    "CM",
    "M",
    "MIN",
    "H",
]


class CatalogResultSerializer(serializers.Serializer):
    id = serializers.UUIDField()

    version = serializers.IntegerField(required=False)

    revision = serializers.IntegerField(required=False)

    status = serializers.CharField(required=False)


class ProductSearchSerializer(PaginationSerializer):
    search = serializers.CharField(
        max_length=200,
        allow_blank=True,
        default="",
    )

    category_id = serializers.UUIDField(
        required=False,
        default=None,
    )

    status = serializers.ChoiceField(
        choices=LIFECYCLE_STATES,
        required=False,
        default=None,
    )


class CategoryCreateSerializer(serializers.Serializer):
    code = serializers.RegexField(
        regex=r"^[a-z0-9][a-z0-9_-]{0,79}$",
    )

    name = serializers.CharField(max_length=200)

    description = serializers.CharField(
        max_length=2000,
        allow_blank=True,
        default="",
    )

    parent_id = serializers.UUIDField(
        allow_null=True,
        default=None,
    )


class CategoryUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)

    description = serializers.CharField(
        max_length=2000,
        allow_blank=True,
        default="",
    )

    is_active = serializers.BooleanField()


class ProductFieldsSerializer(serializers.Serializer):
    category_id = serializers.UUIDField(
        allow_null=True,
        default=None,
    )

    name = serializers.CharField(max_length=200)

    brand = serializers.CharField(
        max_length=150,
        allow_blank=True,
        default="",
    )

    description = serializers.CharField(
        max_length=10000,
        allow_blank=True,
        default="",
    )


class ProductCreateSerializer(ProductFieldsSerializer):
    product_type = serializers.ChoiceField(
        choices=["physical", "service"],
        default="physical",
    )


class ProductUpdateSerializer(ProductFieldsSerializer):
    expected_version = serializers.IntegerField(
        min_value=1,
        max_value=9223372036854775806,
    )


class VariantCreateSerializer(serializers.Serializer):
    product_id = serializers.UUIDField()

    sku = serializers.RegexField(
        regex=r"^[A-Z0-9][A-Z0-9._-]{0,79}$",
    )

    name = serializers.CharField(
        max_length=200,
        default="Default",
    )

    unit_code = serializers.ChoiceField(
        choices=UNIT_CODES,
        default="EA",
    )


class VariantUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)

    expected_version = serializers.IntegerField(
        min_value=1,
        max_value=9223372036854775806,
    )


class LifecycleSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=LIFECYCLE_STATES,
    )

    expected_version = serializers.IntegerField(
        min_value=1,
        max_value=9223372036854775806,
    )


class IdentifierSerializer(serializers.Serializer):
    variant_id = serializers.UUIDField()

    identifier_type = serializers.ChoiceField(
        choices=["barcode", "external", "internal"],
    )

    identifier_value = serializers.CharField(
        max_length=128,
    )


class AttributeDefinitionSerializer(serializers.Serializer):
    code = serializers.RegexField(
        regex=r"^[a-z][a-z0-9_]{0,63}$",
    )

    name = serializers.CharField(max_length=150)

    applies_to = serializers.ChoiceField(
        choices=["product", "variant"],
    )

    value_type = serializers.ChoiceField(
        choices=["text", "number", "boolean", "choice"],
    )

    unit_code = serializers.ChoiceField(
        choices=UNIT_CODES,
        allow_null=True,
        default=None,
    )

    allowed_values = serializers.ListField(
        child=serializers.CharField(max_length=150),
        max_length=100,
        default=list,
    )

    def validate(self, attrs):
        value_type = attrs["value_type"]
        choices = attrs["allowed_values"]

        if attrs["unit_code"] is not None and value_type != "number":
            raise serializers.ValidationError(
                "Only numeric attributes may have a unit."
            )

        if value_type == "choice" and not choices:
            raise serializers.ValidationError(
                "Choice attributes require allowed values."
            )

        if value_type != "choice" and choices:
            raise serializers.ValidationError("Unexpected choice values.")

        if len(choices) != len(set(choices)):
            raise serializers.ValidationError("Duplicate choice values.")

        return attrs


class AttributeValueSerializer(serializers.Serializer):
    attribute_id = serializers.UUIDField()

    value = serializers.JSONField()

    def validate_value(self, value):
        if not isinstance(value, (str, int, float, bool)):
            raise serializers.ValidationError(
                "An attribute must contain a scalar value."
            )

        if isinstance(value, str) and len(value) > 1000:
            raise serializers.ValidationError("Attribute value too long.")

        return value


class PriceCreateSerializer(serializers.Serializer):
    expected_revision = serializers.IntegerField(
        min_value=0,
        max_value=9223372036854775806,
    )

    selling_price = serializers.DecimalField(
        max_digits=18,
        decimal_places=4,
        min_value=0,
    )

    acquisition_cost = serializers.DecimalField(
        max_digits=18,
        decimal_places=4,
        min_value=0,
        allow_null=True,
    )

    reason = serializers.CharField(
        max_length=500,
        allow_blank=True,
        default="",
    )


class SupplierFieldsSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)

    email = serializers.EmailField(
        max_length=254,
        allow_blank=True,
        default="",
    )

    phone = serializers.CharField(
        max_length=50,
        allow_blank=True,
        default="",
    )


class SupplierCreateSerializer(SupplierFieldsSerializer):
    code = serializers.RegexField(
        regex=r"^[A-Z0-9][A-Z0-9_-]{0,79}$",
    )


class SupplierUpdateSerializer(SupplierFieldsSerializer):
    is_active = serializers.BooleanField()


class SupplierLinkSerializer(serializers.Serializer):
    variant_id = serializers.UUIDField()

    supplier_id = serializers.UUIDField()

    supplier_sku = serializers.CharField(
        max_length=128,
        allow_blank=True,
        default="",
    )

    lead_time_days = serializers.IntegerField(
        min_value=0,
        max_value=3650,
        allow_null=True,
        default=None,
    )

    is_preferred = serializers.BooleanField(
        default=False,
    )


class MediaCreateSerializer(serializers.Serializer):
    product_id = serializers.UUIDField()

    content_type = serializers.ChoiceField(
        choices=[
            "image/jpeg",
            "image/png",
            "image/webp",
        ],
    )

    byte_size = serializers.IntegerField(
        min_value=1,
        max_value=10485760,
    )

    checksum_sha256 = serializers.RegexField(
        regex=r"^[0-9a-f]{64}$",
    )

    alt_text = serializers.CharField(
        max_length=500,
        allow_blank=True,
        default="",
    )

    sort_order = serializers.IntegerField(
        min_value=0,
        max_value=10000,
        default=0,
    )


class ProductReadSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    category_id = serializers.UUIDField(allow_null=True)
    name = serializers.CharField()
    brand = serializers.CharField(allow_blank=True)
    description = serializers.CharField(allow_blank=True)
    product_type = serializers.CharField()
    status = serializers.CharField()
    version = serializers.IntegerField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class VariantReadSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    product_id = serializers.UUIDField()
    sku = serializers.CharField()
    name = serializers.CharField()
    unit_code = serializers.CharField()
    status = serializers.CharField()
    version = serializers.IntegerField()
    is_sellable = serializers.BooleanField()

    selling_price = serializers.CharField(
        allow_null=True,
    )

    currency_code = serializers.CharField(
        allow_null=True,
    )

    price_revision = serializers.IntegerField(
        allow_null=True,
    )

    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class PriceReadSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    variant_id = serializers.UUIDField()
    revision = serializers.IntegerField()
    currency_code = serializers.CharField()
    selling_price = serializers.CharField()
    effective_at = serializers.DateTimeField()


class PrivatePriceReadSerializer(PriceReadSerializer):
    acquisition_cost = serializers.CharField(
        allow_null=True,
    )

    reason = serializers.CharField(allow_blank=True)

    changed_by = serializers.UUIDField()


class ReferenceRecordSerializer(serializers.Serializer):
    id = serializers.UUIDField(required=False)

    organization_id = serializers.UUIDField(
        required=False,
    )

    code = serializers.CharField(required=False)

    name = serializers.CharField(required=False)
