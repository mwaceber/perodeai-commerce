from decimal import Decimal

from rest_framework import serializers

from apps.inventory.serializers import QuantityField
from apps.tenancy.management_serializers import (
    PaginationSerializer,
)

PAYMENT_METHODS = [
    "cash",
    "mobile_money",
    "bank_transfer",
    "card",
]


class AmountField(serializers.DecimalField):
    def __init__(self, **kwargs):
        super().__init__(
            max_digits=28,
            decimal_places=2,
            min_value=Decimal("0.00"),
            **kwargs,
        )


class PositiveAmountField(serializers.DecimalField):
    def __init__(self, **kwargs):
        super().__init__(
            max_digits=28,
            decimal_places=2,
            min_value=Decimal("0.01"),
            **kwargs,
        )


class CustomerCreateSerializer(serializers.Serializer):
    display_name = serializers.CharField(
        max_length=200,
    )

    external_reference = serializers.CharField(
        max_length=128,
        allow_null=True,
        default=None,
    )


class SaleLineInputSerializer(serializers.Serializer):
    lot_id = serializers.UUIDField()

    quantity = QuantityField()

    reservation_id = serializers.UUIDField(
        allow_null=True,
        default=None,
    )

    line_discount = AmountField(
        default=Decimal("0.00"),
    )


class DraftCreateSerializer(serializers.Serializer):
    warehouse_id = serializers.UUIDField()

    customer_id = serializers.UUIDField(
        allow_null=True,
        default=None,
    )

    transaction_discount = AmountField(
        default=Decimal("0.00"),
    )

    lines = SaleLineInputSerializer(
        many=True,
        min_length=1,
        max_length=100,
    )

    def validate_lines(self, lines):
        lots = [line["lot_id"] for line in lines]

        if len(lots) != len(set(lots)):
            raise serializers.ValidationError("Consolidate duplicate inventory lots.")

        reservations = [
            line["reservation_id"]
            for line in lines
            if line["reservation_id"] is not None
        ]

        if len(reservations) != len(set(reservations)):
            raise serializers.ValidationError("Duplicate reservation identifiers.")

        return lines


class SaleActionSerializer(serializers.Serializer):
    sale_id = serializers.UUIDField()


class PaymentInputSerializer(serializers.Serializer):
    method = serializers.ChoiceField(
        choices=PAYMENT_METHODS,
    )

    amount = PositiveAmountField()

    external_reference = serializers.CharField(
        max_length=128,
        allow_null=True,
        default=None,
    )

    reason = serializers.CharField(
        max_length=1000,
        allow_blank=True,
        default="",
    )

    def validate(self, attrs):
        if attrs["method"] != "cash" and attrs["external_reference"] is None:
            raise serializers.ValidationError(
                "Electronic payments require a reference."
            )

        return attrs


class CompleteSaleSerializer(SaleActionSerializer):
    payments = PaymentInputSerializer(
        many=True,
        max_length=20,
        allow_empty=True,
        default=list,
    )


class RecordPaymentSerializer(PaymentInputSerializer):
    sale_id = serializers.UUIDField()


class ReturnSerializer(SaleActionSerializer):
    sale_line_id = serializers.UUIDField()

    quantity = QuantityField()

    restock = serializers.BooleanField(
        required=True,
    )

    reason = serializers.CharField(
        max_length=1000,
    )


class RefundSerializer(SaleActionSerializer):
    original_payment_id = serializers.UUIDField()

    amount = PositiveAmountField()

    external_reference = serializers.CharField(
        max_length=128,
        allow_null=True,
        default=None,
    )

    reason = serializers.CharField(
        max_length=1000,
    )


class SalesQuerySerializer(PaginationSerializer):
    sale_id = serializers.UUIDField(
        required=False,
        default=None,
    )

    warehouse_id = serializers.UUIDField(
        required=False,
        default=None,
    )


class SalesCommandResultSerializer(serializers.Serializer):
    command_id = serializers.UUIDField()

    replayed = serializers.BooleanField()

    sale_id = serializers.UUIDField(required=False)

    customer_id = serializers.UUIDField(required=False)

    payment_id = serializers.UUIDField(required=False)

    return_id = serializers.UUIDField(required=False)

    refund_id = serializers.UUIDField(required=False)

    status = serializers.CharField(required=False)

    receipt_number = serializers.CharField(
        required=False,
    )


class SaleReadSerializer(serializers.Serializer):
    id = serializers.UUIDField()

    branch_id = serializers.UUIDField()
    warehouse_id = serializers.UUIDField()

    customer_id = serializers.UUIDField(
        allow_null=True,
    )

    status = serializers.CharField()
    lifecycle_status = serializers.CharField()
    payment_status = serializers.CharField()
    return_status = serializers.CharField()

    currency_code = serializers.CharField()

    gross_amount = serializers.CharField()
    line_discount_total = serializers.CharField()
    transaction_discount = serializers.CharField()
    net_amount = serializers.CharField()
    return_credit = serializers.CharField()

    net_revenue = serializers.CharField(
        allow_null=True,
    )

    total_paid = serializers.CharField()
    total_refunded = serializers.CharField()
    net_received = serializers.CharField()

    outstanding_amount = serializers.CharField()
    refund_due = serializers.CharField()

    receipt_number = serializers.CharField(
        allow_null=True,
    )

    created_at = serializers.DateTimeField()

    completed_at = serializers.DateTimeField(
        allow_null=True,
    )


class ProfitReadSerializer(SaleReadSerializer):
    original_cogs = serializers.CharField()
    reversed_cogs = serializers.CharField()
    net_cogs = serializers.CharField()
    gross_profit = serializers.CharField()

    gross_margin_percent = serializers.CharField(
        allow_null=True,
    )


class SaleLineReadSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    line_number = serializers.IntegerField()
    variant_id = serializers.UUIDField()
    lot_id = serializers.UUIDField()

    reservation_id = serializers.UUIDField(
        allow_null=True,
    )

    product_name = serializers.CharField()
    variant_name = serializers.CharField()
    sku = serializers.CharField()
    unit_code = serializers.CharField()
    price_revision = serializers.IntegerField()

    quantity = serializers.CharField()
    unit_price = serializers.CharField()
    gross_amount = serializers.CharField()
    line_discount = serializers.CharField()
    allocated_discount = serializers.CharField()
    net_amount = serializers.CharField()


class PaymentReadSerializer(serializers.Serializer):
    id = serializers.UUIDField()

    entry_type = serializers.CharField()
    method = serializers.CharField()
    amount = serializers.CharField()

    external_reference = serializers.CharField(
        allow_null=True,
    )

    original_payment_id = serializers.UUIDField(
        allow_null=True,
    )

    actor_principal_id = serializers.UUIDField()

    reason = serializers.CharField(
        allow_blank=True,
    )

    occurred_at = serializers.DateTimeField()


class ReturnReadSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    sale_line_id = serializers.UUIDField()
    quantity = serializers.CharField()
    credit_amount = serializers.CharField()
    restock = serializers.BooleanField()
    reason = serializers.CharField()
    occurred_at = serializers.DateTimeField()


class CustomerReadSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    display_name = serializers.CharField()

    external_reference = serializers.CharField(
        allow_null=True,
    )

    created_at = serializers.DateTimeField()


class SaleEventSerializer(serializers.Serializer):
    id = serializers.UUIDField()

    actor_principal_id = serializers.UUIDField()

    request_id = serializers.UUIDField(
        allow_null=True,
    )

    entity_id = serializers.UUIDField(
        allow_null=True,
    )

    event_type = serializers.CharField()
    occurred_at = serializers.DateTimeField()


class ReconciliationSerializer(serializers.Serializer):
    sale_id = serializers.UUIDField()
    warehouse_id = serializers.UUIDField()
    status = serializers.CharField()

    gross_amount = serializers.CharField()
    line_gross = serializers.CharField()
    net_amount = serializers.CharField()
    line_net = serializers.CharField()

    is_consistent = serializers.BooleanField()
