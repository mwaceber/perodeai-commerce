from decimal import Decimal
from uuid import uuid4

import pytest
from django.test import Client

from apps.sales.serializers import (
    CompleteSaleSerializer,
    DraftCreateSerializer,
    PaymentInputSerializer,
    RefundSerializer,
    ReturnSerializer,
)


def draft_payload():
    return {
        "warehouse_id": str(uuid4()),
        "lines": [
            {
                "lot_id": str(uuid4()),
                "quantity": "3",
            }
        ],
    }


def test_valid_sale_draft():
    serializer = DraftCreateSerializer(
        data=draft_payload(),
    )

    assert serializer.is_valid(), serializer.errors

    assert serializer.validated_data["transaction_discount"] == Decimal("0.00")

    assert serializer.validated_data["lines"][0]["quantity"] == Decimal("3.000000")


def test_empty_sale_rejected():
    payload = draft_payload()
    payload["lines"] = []

    serializer = DraftCreateSerializer(data=payload)

    assert not serializer.is_valid()


def test_duplicate_lot_rejected():
    payload = draft_payload()

    payload["lines"].append(payload["lines"][0].copy())

    serializer = DraftCreateSerializer(data=payload)

    assert not serializer.is_valid()


def test_duplicate_reservation_rejected():
    reservation = str(uuid4())

    payload = draft_payload()

    payload["lines"][0]["reservation_id"] = reservation

    payload["lines"].append(
        {
            "lot_id": str(uuid4()),
            "quantity": "1",
            "reservation_id": reservation,
        }
    )

    serializer = DraftCreateSerializer(data=payload)

    assert not serializer.is_valid()


@pytest.mark.parametrize(
    "amount",
    ["-1", "0", "NaN", "Infinity", "10.001"],
)
def test_invalid_payment_amount(amount):
    serializer = PaymentInputSerializer(
        data={
            "method": "cash",
            "amount": amount,
        }
    )

    assert not serializer.is_valid()


def test_payment_requires_external_reference():
    serializer = PaymentInputSerializer(
        data={
            "method": "mobile_money",
            "amount": "25000.00",
        }
    )

    assert not serializer.is_valid()


def test_payment_exact_decimal():
    serializer = PaymentInputSerializer(
        data={
            "method": "cash",
            "amount": "12345.67",
        }
    )

    assert serializer.is_valid(), serializer.errors

    assert serializer.validated_data["amount"] == Decimal("12345.67")


def test_unpaid_checkout_is_supported():
    serializer = CompleteSaleSerializer(
        data={"sale_id": str(uuid4())},
    )

    assert serializer.is_valid()

    assert serializer.validated_data["payments"] == []


def test_refund_requires_original_payment():
    serializer = RefundSerializer(
        data={
            "sale_id": str(uuid4()),
            "amount": "100",
            "reason": "Customer return",
        }
    )

    assert not serializer.is_valid()


def test_return_requires_disposition():
    serializer = ReturnSerializer(
        data={
            "sale_id": str(uuid4()),
            "sale_line_id": str(uuid4()),
            "quantity": "1",
            "reason": "Returned product",
        }
    )

    assert not serializer.is_valid()


def test_anonymous_sales_access_denied():
    response = Client().get(f"/api/v1/organizations/{uuid4()}/sales/transactions/")

    assert response.status_code == 403
