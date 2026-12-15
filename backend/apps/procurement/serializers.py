from decimal import Decimal

from rest_framework import serializers

from apps.inventory.serializers import QuantityField
from apps.sales.serializers import (
    AmountField,
    PositiveAmountField,
)
from apps.tenancy.management_serializers import (
    PaginationSerializer,
)


class UnitCostField(serializers.DecimalField):
    def __init__(self, **kwargs):
        super().__init__(
            max_digits=22,
            decimal_places=4,
            min_value=Decimal("0"),
            **kwargs,
        )


class SupplierProfileSerializer(serializers.Serializer):
    supplier_id = serializers.UUIDField()

    payment_term_days = serializers.IntegerField(
        min_value=0,
        max_value=365,
        default=0,
    )

    expected_lead_days = serializers.IntegerField(
        min_value=0,
        max_value=365,
        default=0,
    )

    purchasing_enabled = serializers.BooleanField(
        default=True,
    )


class SupplierQuoteSerializer(serializers.Serializer):
    supplier_id = serializers.UUIDField()
    variant_id = serializers.UUIDField()
    unit_cost = UnitCostField()

    minimum_quantity = QuantityField()

    valid_until = serializers.DateField(
        allow_null=True,
        default=None,
    )


class PurchaseOrderLineSerializer(serializers.Serializer):
    variant_id = serializers.UUIDField()

    quote_id = serializers.UUIDField(
        allow_null=True,
        default=None,
    )

    quantity = QuantityField()
    unit_cost = UnitCostField()


class PurchaseOrderSerializer(serializers.Serializer):
    supplier_id = serializers.UUIDField()
    warehouse_id = serializers.UUIDField()
    expected_delivery_date = serializers.DateField()

    lines = PurchaseOrderLineSerializer(
        many=True,
        min_length=1,
        max_length=100,
    )

    def validate_lines(self, lines):
        variants = [line["variant_id"] for line in lines]

        if len(variants) != len(set(variants)):
            raise serializers.ValidationError("Duplicate purchase order variants.")

        return lines


class OrderActionSerializer(serializers.Serializer):
    purchase_order_id = serializers.UUIDField()


class ReceiptLineSerializer(serializers.Serializer):
    purchase_order_line_id = serializers.UUIDField()
    lot_id = serializers.UUIDField()
    quantity = QuantityField()


class LandedExpenseSerializer(serializers.Serializer):
    expense_type = serializers.ChoiceField(
        choices=[
            "freight",
            "handling",
            "insurance",
            "nonrecoverable_duty",
            "other",
        ],
    )

    amount = PositiveAmountField()

    charged_by_supplier = serializers.BooleanField(
        default=False,
    )

    description = serializers.CharField(
        max_length=500,
    )


class GoodsReceiptSerializer(OrderActionSerializer):
    delivery_reference = serializers.CharField(
        max_length=128,
    )

    lines = ReceiptLineSerializer(
        many=True,
        min_length=1,
        max_length=100,
    )

    expenses = LandedExpenseSerializer(
        many=True,
        max_length=30,
        allow_empty=True,
        default=list,
    )

    def validate_lines(self, lines):
        ids = [line["purchase_order_line_id"] for line in lines]

        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("One lot per order line per receipt.")

        return lines


class SupplierInvoiceSerializer(OrderActionSerializer):
    receipt_id = serializers.UUIDField()

    invoice_reference = serializers.CharField(
        max_length=128,
    )

    invoice_date = serializers.DateField()

    amount = AmountField()


class SupplierPaymentSerializer(OrderActionSerializer):
    invoice_id = serializers.UUIDField()

    method = serializers.ChoiceField(
        choices=[
            "cash",
            "mobile_money",
            "bank_transfer",
            "card",
        ],
    )

    amount = PositiveAmountField()

    external_reference = serializers.CharField(
        max_length=128,
        allow_null=True,
        default=None,
    )

    def validate(self, attrs):
        if attrs["method"] != "cash" and not attrs["external_reference"]:
            raise serializers.ValidationError(
                "Electronic payments require a reference."
            )

        return attrs


class PurchaseReturnSerializer(OrderActionSerializer):
    receipt_line_id = serializers.UUIDField()
    quantity = QuantityField()

    reason = serializers.CharField(
        max_length=1000,
    )


class SupplierCreditSerializer(OrderActionSerializer):
    invoice_id = serializers.UUIDField()
    purchase_return_id = serializers.UUIDField()

    credit_reference = serializers.CharField(
        max_length=128,
    )

    amount = PositiveAmountField()


class ProcurementQuerySerializer(PaginationSerializer):
    purchase_order_id = serializers.UUIDField(
        required=False,
        default=None,
    )


class ProcurementResultSerializer(serializers.Serializer):
    command_id = serializers.UUIDField()
    replayed = serializers.BooleanField()

    supplier_id = serializers.UUIDField(required=False)
    quote_id = serializers.UUIDField(required=False)

    purchase_order_id = serializers.UUIDField(
        required=False,
    )

    receipt_id = serializers.UUIDField(required=False)
    invoice_id = serializers.UUIDField(required=False)
    payment_id = serializers.UUIDField(required=False)
    return_id = serializers.UUIDField(required=False)
    credit_id = serializers.UUIDField(required=False)

    status = serializers.CharField(required=False)
