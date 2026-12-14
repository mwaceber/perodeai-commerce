from decimal import Decimal
from uuid import uuid4

import pytest
from django.test import Client

from apps.inventory.serializers import (
    AdjustmentSerializer,
    ReceiptSerializer,
    ReorderSerializer,
    ReserveSerializer,
    TransferSerializer,
)


def movement_payload():
    return {
        "warehouse_id": str(uuid4()),
        "lot_id": str(uuid4()),
        "quantity": "10",
        "reason": "Inventory test",
    }


def test_receipt_preserves_exact_decimals():
    serializer = ReceiptSerializer(
        data={
            **movement_payload(),
            "quantity": "10.125000",
            "unit_cost": "12000.1250",
        }
    )

    assert serializer.is_valid(), serializer.errors

    assert serializer.validated_data["quantity"] == Decimal("10.125000")

    assert serializer.validated_data["unit_cost"] == Decimal("12000.1250")


@pytest.mark.parametrize(
    "quantity",
    ["0", "-1", "NaN", "Infinity", "0.1234567"],
)
def test_invalid_quantities(quantity):
    serializer = ReceiptSerializer(
        data={
            **movement_payload(),
            "quantity": quantity,
            "unit_cost": "1000",
        }
    )

    assert not serializer.is_valid()


@pytest.mark.parametrize(
    "cost",
    ["-1", "NaN", "Infinity", "0.12345"],
)
def test_invalid_receipt_cost(cost):
    serializer = ReceiptSerializer(
        data={
            **movement_payload(),
            "unit_cost": cost,
        }
    )

    assert not serializer.is_valid()


def test_transfer_same_warehouse_rejected():
    payload = movement_payload()

    payload["destination_warehouse_id"] = payload["warehouse_id"]

    serializer = TransferSerializer(data=payload)

    assert not serializer.is_valid()


def test_positive_adjustment_requires_cost():
    serializer = AdjustmentSerializer(
        data={
            **movement_payload(),
            "direction": "increase",
        }
    )

    assert not serializer.is_valid()


def test_negative_adjustment_rejects_manual_cost():
    serializer = AdjustmentSerializer(
        data={
            **movement_payload(),
            "direction": "decrease",
            "unit_cost": "500",
        }
    )

    assert not serializer.is_valid()


def test_reservation_lifetime_limit():
    serializer = ReserveSerializer(
        data={
            **movement_payload(),
            "expires_in_minutes": 1441,
        }
    )

    assert not serializer.is_valid()


def test_invalid_reorder_thresholds():
    serializer = ReorderSerializer(
        data={
            "warehouse_id": str(uuid4()),
            "item_id": str(uuid4()),
            "minimum_quantity": "20",
            "reorder_point": "10",
            "target_quantity": "50",
        }
    )

    assert not serializer.is_valid()


def test_anonymous_inventory_access_denied():
    response = Client().get(f"/api/v1/organizations/{uuid4()}/inventory/balances/")

    assert response.status_code == 403
