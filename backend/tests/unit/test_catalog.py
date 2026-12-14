from decimal import Decimal
from uuid import uuid4

import pytest
from django.test import Client

from apps.catalog.serializers import (
    AttributeDefinitionSerializer,
    AttributeValueSerializer,
    IdentifierSerializer,
    MediaCreateSerializer,
    PriceCreateSerializer,
    ProductCreateSerializer,
    ProductUpdateSerializer,
    VariantCreateSerializer,
)


def test_product_default_type():
    serializer = ProductCreateSerializer(
        data={"name": "Test Product"},
    )

    assert serializer.is_valid(), serializer.errors

    assert serializer.validated_data["product_type"] == "physical"


def test_product_update_requires_version():
    serializer = ProductUpdateSerializer(
        data={"name": "Updated Product"},
    )

    assert not serializer.is_valid()


def test_valid_variant():
    serializer = VariantCreateSerializer(
        data={
            "product_id": str(uuid4()),
            "sku": "OUD-050",
            "name": "50 ml",
            "unit_code": "EA",
        }
    )

    assert serializer.is_valid(), serializer.errors


def test_invalid_sku():
    serializer = VariantCreateSerializer(
        data={
            "product_id": str(uuid4()),
            "sku": "invalid sku",
        }
    )

    assert not serializer.is_valid()


def test_invalid_measurement_unit():
    serializer = VariantCreateSerializer(
        data={
            "product_id": str(uuid4()),
            "sku": "VALID-SKU",
            "unit_code": "UNKNOWN",
        }
    )

    assert not serializer.is_valid()


def test_barcode_leading_zero_preserved():
    serializer = IdentifierSerializer(
        data={
            "variant_id": str(uuid4()),
            "identifier_type": "barcode",
            "identifier_value": "001234567890",
        }
    )

    assert serializer.is_valid()

    assert serializer.validated_data["identifier_value"] == "001234567890"


def test_price_uses_decimal():
    serializer = PriceCreateSerializer(
        data={
            "expected_revision": 0,
            "selling_price": "25000.1250",
            "acquisition_cost": "12000.5000",
        }
    )

    assert serializer.is_valid(), serializer.errors

    assert serializer.validated_data["selling_price"] == Decimal("25000.1250")

    assert isinstance(
        serializer.validated_data["selling_price"],
        Decimal,
    )


@pytest.mark.parametrize(
    "price",
    ["-1", "NaN", "Infinity", "10.12345"],
)
def test_invalid_price_rejected(price):
    serializer = PriceCreateSerializer(
        data={
            "expected_revision": 0,
            "selling_price": price,
            "acquisition_cost": None,
        }
    )

    assert not serializer.is_valid()


def test_unknown_acquisition_cost_allowed():
    serializer = PriceCreateSerializer(
        data={
            "expected_revision": 0,
            "selling_price": "10000",
            "acquisition_cost": None,
        }
    )

    assert serializer.is_valid()


def test_choice_attribute_requires_options():
    serializer = AttributeDefinitionSerializer(
        data={
            "code": "concentration",
            "name": "Concentration",
            "applies_to": "product",
            "value_type": "choice",
        }
    )

    assert not serializer.is_valid()


def test_text_attribute_cannot_have_measurement_unit():
    serializer = AttributeDefinitionSerializer(
        data={
            "code": "description",
            "name": "Description",
            "applies_to": "product",
            "value_type": "text",
            "unit_code": "ML",
        }
    )

    assert not serializer.is_valid()


def test_attribute_rejects_object_value():
    serializer = AttributeValueSerializer(
        data={
            "attribute_id": str(uuid4()),
            "value": {"arbitrary": "object"},
        }
    )

    assert not serializer.is_valid()


def test_media_rejects_unsupported_content_type():
    serializer = MediaCreateSerializer(
        data={
            "product_id": str(uuid4()),
            "content_type": "application/javascript",
            "byte_size": 1000,
            "checksum_sha256": "a" * 64,
        }
    )

    assert not serializer.is_valid()


def test_anonymous_catalogue_access_denied():
    response = Client().get(f"/api/v1/organizations/{uuid4()}/catalog/products/")

    assert response.status_code == 403
