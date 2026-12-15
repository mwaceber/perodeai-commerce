from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from rest_framework.exceptions import ValidationError

from apps.integrity.transactions import strict_validate
from apps.procurement.serializers import (
    GoodsReceiptSerializer,
    PurchaseOrderSerializer,
    SupplierPaymentSerializer,
)


def order_payload():
    return {
        "supplier_id": str(uuid4()),
        "warehouse_id": str(uuid4()),
        "expected_delivery_date": date.today().isoformat(),
        "lines": [
            {
                "variant_id": str(uuid4()),
                "quantity": "30",
                "unit_cost": "12000.0000",
            }
        ],
    }


def receipt_payload():
    return {
        "purchase_order_id": str(uuid4()),
        "delivery_reference": "TEST-GRN-01",
        "lines": [
            {
                "purchase_order_line_id": str(uuid4()),
                "lot_id": str(uuid4()),
                "quantity": "5",
            }
        ],
    }


def test_valid_purchase_order():
    result = strict_validate(
        PurchaseOrderSerializer,
        order_payload(),
    )

    assert result["lines"][0]["unit_cost"] == Decimal("12000.0000")

    assert result["lines"][0]["quantity"] == Decimal("30")


@pytest.mark.parametrize(
    "cost",
    ["-1", "NaN", "Infinity", "1.00001"],
)
def test_invalid_purchase_cost(cost):
    payload = order_payload()

    payload["lines"][0]["unit_cost"] = cost

    with pytest.raises(ValidationError):
        strict_validate(PurchaseOrderSerializer, payload)


def test_duplicate_variant_rejected():
    payload = order_payload()

    payload["lines"].append(payload["lines"][0].copy())

    with pytest.raises(ValidationError):
        strict_validate(PurchaseOrderSerializer, payload)


def test_duplicate_receipt_line_rejected():
    payload = receipt_payload()

    payload["lines"].append(payload["lines"][0].copy())

    with pytest.raises(ValidationError):
        strict_validate(GoodsReceiptSerializer, payload)


def test_receipt_cost_override_rejected():
    payload = receipt_payload()

    payload["lines"][0]["unit_cost"] = "1.00"

    with pytest.raises(ValidationError):
        strict_validate(GoodsReceiptSerializer, payload)


def test_receipt_allocation_override_rejected():
    payload = receipt_payload()

    payload["lines"][0]["landed_expense"] = "100"

    with pytest.raises(ValidationError):
        strict_validate(GoodsReceiptSerializer, payload)


def test_electronic_supplier_payment_requires_reference():
    serializer = SupplierPaymentSerializer(
        data={
            "purchase_order_id": str(uuid4()),
            "invoice_id": str(uuid4()),
            "amount": "1000.00",
            "method": "bank_transfer",
        }
    )

    assert not serializer.is_valid()


def test_empty_goods_receipt_rejected():
    payload = receipt_payload()

    payload["lines"] = []

    with pytest.raises(ValidationError):
        strict_validate(GoodsReceiptSerializer, payload)


def test_expense_defaults():
    result = strict_validate(
        GoodsReceiptSerializer,
        receipt_payload(),
    )

    assert result["expenses"] == []
