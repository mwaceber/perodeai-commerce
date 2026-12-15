from decimal import Decimal

from rest_framework import serializers

from apps.tenancy.management_serializers import (
    PaginationSerializer,
)


class QuantityField(serializers.DecimalField):
    def __init__(self, **kwargs):
        super().__init__(
            max_digits=20,
            decimal_places=6,
            min_value=Decimal("0.000001"),
            **kwargs,
        )


class NonnegativeQuantityField(serializers.DecimalField):
    def __init__(self, **kwargs):
        super().__init__(
            max_digits=20,
            decimal_places=6,
            min_value=Decimal("0"),
            **kwargs,
        )


class UnitCostField(serializers.DecimalField):
    def __init__(self, **kwargs):
        super().__init__(
            max_digits=18,
            decimal_places=4,
            min_value=Decimal("0"),
            **kwargs,
        )


class WarehouseCreateSerializer(serializers.Serializer):
    branch_id = serializers.UUIDField()

    code = serializers.RegexField(
        regex=r"^[A-Z0-9][A-Z0-9_-]{0,63}$",
    )

    name = serializers.CharField(max_length=200)

    warehouse_type = serializers.ChoiceField(
        choices=[
            "general",
            "retail",
            "distribution",
            "storage",
        ],
        default="general",
    )


class WarehouseStatusSerializer(serializers.Serializer):
    warehouse_id = serializers.UUIDField()

    is_active = serializers.BooleanField()


class ItemCreateSerializer(serializers.Serializer):
    variant_id = serializers.UUIDField()

    tracking_mode = serializers.ChoiceField(
        choices=["none", "batch", "expiry"],
        default="none",
    )


class LotCreateSerializer(serializers.Serializer):
    item_id = serializers.UUIDField()

    lot_code = serializers.CharField(max_length=128)

    manufactured_on = serializers.DateField(
        allow_null=True,
        default=None,
    )

    expires_on = serializers.DateField(
        allow_null=True,
        default=None,
    )

    def validate(self, attrs):
        manufactured = attrs["manufactured_on"]
        expires = attrs["expires_on"]

        if manufactured is not None and expires is not None and manufactured > expires:
            raise serializers.ValidationError("Expiration precedes manufacture.")

        return attrs


class StockQuantitySerializer(serializers.Serializer):
    warehouse_id = serializers.UUIDField()

    lot_id = serializers.UUIDField()

    quantity = QuantityField()


class StockMovementSerializer(StockQuantitySerializer):
    reason = serializers.CharField(max_length=1000)


class ReceiptSerializer(StockMovementSerializer):
    unit_cost = UnitCostField()


class IssueSerializer(StockMovementSerializer):
    pass


class TransferSerializer(StockMovementSerializer):
    destination_warehouse_id = serializers.UUIDField()

    def validate(self, attrs):
        if attrs["warehouse_id"] == attrs["destination_warehouse_id"]:
            raise serializers.ValidationError("Transfer requires different warehouses.")

        return attrs


class AdjustmentSerializer(StockMovementSerializer):
    direction = serializers.ChoiceField(
        choices=["increase", "decrease"],
    )

    unit_cost = UnitCostField(
        allow_null=True,
        default=None,
    )

    def validate(self, attrs):
        if attrs["direction"] == "increase" and attrs["unit_cost"] is None:
            raise serializers.ValidationError("Positive adjustments require unit cost.")

        if attrs["direction"] == "decrease" and attrs["unit_cost"] is not None:
            raise serializers.ValidationError(
                "Negative adjustments use inventory valuation."
            )

        return attrs


class ReserveSerializer(StockQuantitySerializer):
    expires_in_minutes = serializers.IntegerField(
        min_value=1,
        max_value=1440,
        default=15,
    )


class ReservationResolutionSerializer(serializers.Serializer):
    reservation_id = serializers.UUIDField()


class ReorderSerializer(serializers.Serializer):
    warehouse_id = serializers.UUIDField()
    item_id = serializers.UUIDField()

    minimum_quantity = NonnegativeQuantityField()

    reorder_point = NonnegativeQuantityField()

    target_quantity = NonnegativeQuantityField()

    is_active = serializers.BooleanField(default=True)

    def validate(self, attrs):
        if not (
            attrs["minimum_quantity"]
            <= attrs["reorder_point"]
            <= attrs["target_quantity"]
        ):
            raise serializers.ValidationError("Invalid replenishment thresholds.")

        return attrs


class InventoryQuerySerializer(PaginationSerializer):
    warehouse_id = serializers.UUIDField(
        required=False,
        default=None,
    )


class InventoryResultSerializer(serializers.Serializer):
    operation_id = serializers.UUIDField()
    replayed = serializers.BooleanField()

    warehouse_id = serializers.UUIDField(required=False)

    destination_warehouse_id = serializers.UUIDField(
        required=False,
    )

    item_id = serializers.UUIDField(required=False)

    lot_id = serializers.UUIDField(required=False)

    default_lot_id = serializers.UUIDField(
        required=False,
        allow_null=True,
    )

    reservation_id = serializers.UUIDField(required=False)

    quantity = serializers.CharField(required=False)

    expires_at = serializers.DateTimeField(required=False)

    direction = serializers.CharField(required=False)

    status = serializers.CharField(required=False)

    original_operation_id = serializers.UUIDField(
        required=False,
    )


class BalanceSerializer(serializers.Serializer):
    warehouse_id = serializers.UUIDField()
    branch_id = serializers.UUIDField()
    item_id = serializers.UUIDField()
    variant_id = serializers.UUIDField()
    lot_id = serializers.UUIDField()

    lot_code = serializers.CharField()

    expires_on = serializers.DateField(allow_null=True)

    sku = serializers.CharField()
    unit_code = serializers.CharField()

    on_hand = serializers.CharField()
    reserved = serializers.CharField()
    available = serializers.CharField()
    sellable_available = serializers.CharField()

    version = serializers.IntegerField()
    updated_at = serializers.DateTimeField()


class ValuationSerializer(BalanceSerializer):
    inventory_value = serializers.CharField()

    average_unit_cost = serializers.CharField(
        allow_null=True,
    )


class MovementSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    operation_id = serializers.UUIDField()
    warehouse_id = serializers.UUIDField()
    lot_id = serializers.UUIDField()

    movement_type = serializers.CharField()

    quantity_delta = serializers.CharField()
    reserved_delta = serializers.CharField()

    balance_version = serializers.IntegerField()
    occurred_at = serializers.DateTimeField()


class ExpiryBatchSerializer(serializers.Serializer):
    limit = serializers.IntegerField(
        min_value=1,
        max_value=100,
        default=50,
    )


class ExpiryBatchResultSerializer(serializers.Serializer):
    expired_count = serializers.IntegerField()


class InventoryReversalSerializer(serializers.Serializer):
    original_operation_id = serializers.UUIDField()

    reason = serializers.CharField(
        max_length=1000,
    )
