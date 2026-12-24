"""Contracts shared with the domain commands. No independent balance calculations."""

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers as s
from rest_framework.response import Response

from apps.accounting.views import AccountingJSONParser
from apps.accounts.security import request_uuid
from apps.accounts.views import NoStoreAPIView
from apps.catalog import serializers as catalog
from apps.integrity.transactions import strict_validate
from apps.inventory import serializers as inventory
from apps.procurement import serializers as procurement
from apps.sales import serializers as sales
from apps.tenancy import management_serializers as team
from apps.tenancy.onboarding import actor_arguments, json_call


class RegisterQuery(s.Serializer):
    resource = s.ChoiceField(
        choices=[
            "suppliers",
            "variants",
            "catalogue",
            "sku",
            "catalogue_branches",
            "my_products",
            "product_requests",
            "orders",
            "order_lines",
            "deliveries",
            "stock",
            "branch_stock",
            "branch_history",
            "proposals",
            "counts",
            "movements",
            "customers",
            "sales",
            "receivables",
            "refunds",
            "permissions",
            "members",
            "statements",
        ]
    )
    target = s.UUIDField(default=None)
    search = s.CharField(max_length=128, allow_blank=True, default="")
    offset = s.IntegerField(min_value=0, max_value=100000, default=0)
    from_day = s.DateField(default=None)
    through_day = s.DateField(default=None)

    def validate(self, data):
        if data["resource"] in (
            "movements",
            "catalogue",
            "sku",
            "catalogue_branches",
            "my_products",
            "product_requests",
        ) and any(
            data[key] is not None for key in ("target", "from_day", "through_day")
        ):
            raise s.ValidationError("Filter by search term and offset only.")
        if (
            data["resource"] in ("stock", "branch_stock", "order_lines")
            and not data["target"]
        ):
            raise s.ValidationError("Select a warehouse or order.")
        if data["resource"] == "statements" and (
            not data["from_day"]
            or not data["through_day"]
            or data["from_day"] > data["through_day"]
        ):
            raise s.ValidationError("Choose a valid reporting period.")
        return data


class Register(NoStoreAPIView):
    parser_classes = [AccountingJSONParser]

    @extend_schema(
        operation_id="retail_register",
        tags=["Retail"],
        request=RegisterQuery,
        responses=OpenApiTypes.OBJECT,
    )
    def post(self, request, organization_id):
        data = strict_validate(RegisterQuery, request.data)
        if data["resource"] == "sku":
            if data["offset"] or not data["search"]:
                raise s.ValidationError("Enter one exact SKU.")
            rows = json_call(
                "SELECT platform.sku_match(%s,%s,%s,%s,%s)::text",
                [
                    *actor_arguments(request),
                    organization_id,
                    request_uuid(request),
                    data["search"],
                ],
            )
            return Response({"items": rows, "has_more": False})
        if data["resource"] in {
            "catalogue_branches",
            "my_products",
            "product_requests",
        }:
            rows = json_call(
                "SELECT platform.catalogue_queue(%s,%s,%s,%s,%s,%s,%s)::text",
                [
                    *actor_arguments(request),
                    organization_id,
                    request_uuid(request),
                    data["resource"],
                    data["search"],
                    data["offset"],
                ],
            )
            return Response({"items": rows[:50], "has_more": len(rows) > 50})
        if data["resource"] in {"branch_stock", "branch_history", "proposals"}:
            rows = json_call(
                "SELECT platform.branch_stock_read(%s,%s,%s,%s,%s,%s,%s,%s)::text",
                [
                    *actor_arguments(request),
                    organization_id,
                    request_uuid(request),
                    data["resource"],
                    data["target"],
                    data["search"],
                    data["offset"],
                ],
            )
            return Response({"items": rows[:50], "has_more": len(rows) > 50})
        reviews = {
            "movements": "SELECT platform.stock_history(%s,%s,%s,%s,%s,%s)::text",
            "catalogue": "SELECT platform.catalogue_review(%s,%s,%s,%s,%s,%s)::text",
        }
        if data["resource"] in reviews:
            rows = json_call(
                reviews[data["resource"]],
                [
                    *actor_arguments(request),
                    organization_id,
                    request_uuid(request),
                    data["search"],
                    data["offset"],
                ],
            )
            return Response({"items": rows[:50], "has_more": len(rows) > 50})
        rows = json_call(
            "SELECT platform.operations_read(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)::text",
            [
                *actor_arguments(request),
                organization_id,
                request_uuid(request),
                data["resource"],
                data["target"],
                data["search"],
                data["offset"],
                data["from_day"],
                data["through_day"],
            ],
        )
        if data["resource"] in {"order_lines", "permissions", "statements"}:
            return Response({"items": rows, "has_more": False})
        return Response({"items": rows[:50], "has_more": len(rows) > 50})


class CatalogueEdit(catalog.PriceCreateSerializer):
    variant_id = s.UUIDField()
    product_version = s.IntegerField(min_value=1, max_value=9223372036854775806)
    variant_version = s.IntegerField(min_value=1, max_value=9223372036854775806)
    name = s.CharField(max_length=200)
    variant = s.CharField(max_length=200)
    reason = s.CharField(max_length=500)

    def validate_selling_price(self, value):
        if value <= 0:
            raise s.ValidationError("Enter a positive retail price.")
        return value


class SupplierTerms(s.Serializer):
    payment_term_days = s.IntegerField(min_value=0, max_value=365)
    expected_lead_days = s.IntegerField(min_value=0, max_value=365)
    purchasing_enabled = s.BooleanField()


class SupplierCreate(SupplierTerms, catalog.SupplierCreateSerializer):
    pass


class RevisionTimestamp(s.DateTimeField):
    def to_internal_value(self, value):
        return super().to_internal_value(value).isoformat(timespec="microseconds")


class SupplierEdit(SupplierTerms, catalog.SupplierUpdateSerializer):
    supplier_id = s.UUIDField()
    # DjangoJSONEncoder truncates datetime microseconds. Preserve revision strings.
    updated_at = RevisionTimestamp()
    terms_updated = RevisionTimestamp(allow_null=True)

    def validate(self, data):
        if data["purchasing_enabled"] and not data["is_active"]:
            raise s.ValidationError("Turn off purchasing before deactivating.")
        return data


class OrderClosure(procurement.OrderActionSerializer):
    expected_status = s.ChoiceField(
        choices=["draft", "approved", "ordered", "partially_received"]
    )
    expected_received = sales.AmountField()


class PurchaseReturn(procurement.PurchaseReturnSerializer):
    expected_remaining = inventory.QuantityField()


class CustomerCreate(sales.CustomerCreateSerializer):
    enrolled = s.BooleanField()


class CustomerEdit(CustomerCreate):
    customer_id = s.UUIDField()
    revision = s.IntegerField(min_value=0)


class StockSnapshot(s.Serializer):
    expected_on_hand = inventory.NonnegativeQuantityField()


class Transfer(StockSnapshot, inventory.TransferSerializer):
    pass


class BranchTransfer(Transfer):
    balance_version = s.IntegerField(min_value=0, max_value=9223372036854775807)


class ProposeCount(StockSnapshot):
    warehouse_id = s.UUIDField()
    lot_id = s.UUIDField()
    counted = inventory.NonnegativeQuantityField()
    balance_version = s.IntegerField(min_value=0, max_value=9223372036854775807)
    reason = s.CharField(max_length=1000)


class ReviewCount(s.Serializer):
    proposal_id = s.UUIDField()
    decision = s.ChoiceField(choices=["approve", "reject"])
    unit_cost = inventory.UnitCostField(allow_null=True, default=None)
    reason = s.CharField(max_length=1000)


class Adjustment(StockSnapshot, inventory.AdjustmentSerializer):
    pass


class Stocktake(StockSnapshot):
    warehouse_id = s.UUIDField()
    lot_id = s.UUIDField()
    counted = inventory.NonnegativeQuantityField()
    reason = s.CharField(max_length=1000)
    unit_cost = inventory.UnitCostField(allow_null=True, default=None)

    def validate(self, data):
        if (data["counted"] > data["expected_on_hand"]) != (
            data["unit_cost"] is not None
        ):
            raise s.ValidationError("Specify cost only for additional stock.")
        return data


class InvoicePosition(s.Serializer):
    paid = sales.AmountField()
    refunded = sales.AmountField()
    credit = sales.AmountField()


class CustomerPayment(InvoicePosition, sales.RecordPaymentSerializer):
    pass


class CustomerReturn(InvoicePosition, sales.ReturnSerializer):
    pass


class CustomerRefund(InvoicePosition, sales.RefundSerializer):
    pass


class BranchEdit(team.BranchUpdateSerializer):
    branch_id = s.UUIDField()
    updated_at = RevisionTimestamp()


class MemberEdit(team.MembershipUpdateSerializer):
    principal_id = s.UUIDField()
    updated_at = RevisionTimestamp()


class CancelInvite(s.Serializer):
    invitation_id = s.UUIDField()


COMMANDS = {
    "supplier_create": SupplierCreate,
    "supplier_edit": SupplierEdit,
    "order_create": procurement.PurchaseOrderSerializer,
    **{
        "order_" + name: procurement.OrderActionSerializer
        for name in ("approve", "place")
    },
    "order_cancel": OrderClosure,
    "order_close_short": OrderClosure,
    "purchase_return": PurchaseReturn,
    "customer_create": CustomerCreate,
    "customer_edit": CustomerEdit,
    "transfer": Transfer,
    "adjustment": Adjustment,
    "stocktake": Stocktake,
    "customer_payment": CustomerPayment,
    "customer_return": CustomerReturn,
    "customer_refund": CustomerRefund,
    "branch_create": team.BranchCreateSerializer,
    "branch_edit": BranchEdit,
    "member_edit": MemberEdit,
    "invite": team.EmployeeInvitationSerializer,
    "invite_cancel": CancelInvite,
}
