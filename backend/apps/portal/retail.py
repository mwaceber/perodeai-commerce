"""Workspace contracts. Each POST is one durable domain transaction."""

from decimal import Decimal
from uuid import UUID

from django.urls import path
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers as s
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.accounting.views import AccountingJSONParser
from apps.accounts.security import request_uuid
from apps.accounts.serializers import ErrorSerializer
from apps.accounts.views import NoStoreAPIView
from apps.catalog.serializers import UNIT_CODES
from apps.integrity.transactions import execute_command, strict_validate
from apps.inventory.serializers import (
    QuantityField,
    ReceiptSerializer,
    UnitCostField,
    WarehouseCreateSerializer,
)
from apps.procurement.serializers import (
    GoodsReceiptSerializer,
    SupplierCreditSerializer,
    SupplierInvoiceSerializer,
    SupplierPaymentSerializer,
)
from apps.sales.serializers import (
    PAYMENT_METHODS,
    AmountField,
    PaymentInputSerializer,
    PositiveAmountField,
)
from apps.tenancy import onboarding
from apps.tenancy.onboarding import actor_arguments, encode_payload, json_call

from .operations import (
    COMMANDS,
    BranchTransfer,
    CatalogueEdit,
    ProposeCount,
    Register,
    ReviewCount,
)


class RetailProductSerializer(s.Serializer):
    name = s.CharField(max_length=200)
    sku = s.RegexField(r"^[A-Z0-9][A-Z0-9._-]{0,79}$")
    variant = s.CharField(max_length=200, default="Default")
    unit_code = s.ChoiceField(choices=UNIT_CODES, default="EA")
    price = s.DecimalField(max_digits=18, decimal_places=4, min_value=Decimal("0.0001"))


class ProposeProduct(RetailProductSerializer):
    branch_id = s.UUIDField()
    acquisition_cost = UnitCostField()
    supplier_code = s.RegexField(r"^[A-Z0-9][A-Z0-9_-]{0,79}$")
    supplier_name = s.CharField(max_length=200, default=None, allow_null=True)
    payment_term_days = s.IntegerField(
        min_value=0, max_value=365, default=None, allow_null=True
    )
    expected_lead_days = s.IntegerField(
        min_value=0, max_value=365, default=None, allow_null=True
    )
    warehouse_code = s.RegexField(r"^[A-Z0-9][A-Z0-9_-]{0,63}$")
    warehouse_name = s.CharField(max_length=200, default=None, allow_null=True)

    def validate(self, data):
        new = data["supplier_name"] is not None
        if any(
            (data[field] is not None) != new
            for field in ("expected_lead_days", "payment_term_days")
        ):
            raise s.ValidationError(
                "Enter lead time and payment terms only for a new supplier."
            )
        return data


class ReviewProduct(s.Serializer):
    catalogue_request_id = s.UUIDField()
    decision = s.ChoiceField(choices=["approve", "reject"])
    reason = s.CharField(max_length=500)


class RetailLineSerializer(s.Serializer):
    lot_id = s.UUIDField()
    quantity = QuantityField()
    unit_price = UnitCostField()


class RetailCheckoutSerializer(s.Serializer):
    warehouse_id = s.UUIDField()
    customer_id = s.UUIDField(default=None, allow_null=True)
    lines = RetailLineSerializer(many=True, min_length=1, max_length=100)
    payments = PaymentInputSerializer(
        many=True, min_length=1, max_length=20, required=False
    )
    # Preserve the original payload shape for existing single-tender command keys.
    method = s.ChoiceField(choices=PAYMENT_METHODS, required=False)
    payment_amount = PositiveAmountField(required=False)
    external_reference = s.CharField(max_length=128, default=None, allow_null=True)
    confirmed = s.BooleanField()

    def validate(self, data):
        if not data["confirmed"]:
            raise ValidationError("Confirm receipt of funds first.")
        if "payments" in data:
            if {"method", "payment_amount", "external_reference"}.intersection(
                self.initial_data
            ):
                raise ValidationError(
                    "Use payments or single payment fields, never both."
                )
            del data["external_reference"]
            refs = [
                (p["method"], p["external_reference"])
                for p in data["payments"]
                if p["external_reference"]
            ]
            if len(set(refs)) != len(refs):
                raise ValidationError("Duplicate payment reference.")
        elif "method" not in data or "payment_amount" not in data:
            raise ValidationError(
                "Payments or a single payment method and amount are required."
            )
        elif data["method"] != "cash" and not data["external_reference"]:
            raise ValidationError("A confirmed payment reference is required.")
        if len({row["lot_id"] for row in data["lines"]}) != len(data["lines"]):
            raise ValidationError("Consolidate duplicate lots.")
        return data


class RetailOptionsSerializer(s.Serializer):
    warehouse_id = s.UUIDField(default=None)
    search = s.CharField(max_length=120, allow_blank=True, default="")


class RetailOptions(NoStoreAPIView):
    statement = "SELECT platform.retail_options(%s,%s,%s,%s,%s,%s)::text"

    @extend_schema(
        tags=["Retail"],
        parameters=[RetailOptionsSerializer],
        responses=OpenApiTypes.OBJECT,
    )
    def get(self, request, organization_id):
        query = strict_validate(RetailOptionsSerializer, request.query_params)
        result = json_call(
            self.statement,
            [
                *actor_arguments(request),
                organization_id,
                request_uuid(request),
                query["warehouse_id"],
                query["search"],
            ],
        )
        result["has_more"] = len(result["items"]) > 100
        result["items"] = result["items"][:100]
        return Response(result)


class RetailLookupSerializer(s.Serializer):
    resource = s.ChoiceField(choices=["orders", "lines", "customers"])
    search = s.CharField(max_length=128, allow_blank=True, default="")
    offset = s.IntegerField(min_value=0, max_value=2147483647, default=0)
    purchase_order_id = s.UUIDField(required=False)

    def validate(self, data):
        if (data["resource"] == "lines") != ("purchase_order_id" in data):
            raise ValidationError("Supply a purchase order only for line lookup.")
        return data


class ReceivingLookupSerializer(RetailLookupSerializer):
    resource = s.ChoiceField(choices=["orders", "lines"])
    offset = s.IntegerField(min_value=0, max_value=100000, default=0)


class RetailLookup(NoStoreAPIView):
    """Keep customer names and references out of access log URLs."""

    parser_classes = [AccountingJSONParser]

    @extend_schema(
        operation_id="retail_lookup",
        tags=["Retail"],
        request=RetailLookupSerializer,
        responses=OpenApiTypes.OBJECT,
    )
    def post(self, request, organization_id):
        return self.lookup(
            request,
            organization_id,
            RetailLookupSerializer,
            "SELECT platform.retail_lookup(%s,%s,%s,%s,%s,%s,%s,%s)::text",
        )

    def lookup(self, request, organization_id, contract, statement):
        query = strict_validate(contract, request.data)
        rows = json_call(
            statement,
            [
                *actor_arguments(request),
                organization_id,
                request_uuid(request),
                query["resource"],
                query["search"],
                query["offset"],
                query.get("purchase_order_id"),
            ],
        )
        if query["resource"] == "lines":
            return Response({"items": rows, "has_more": False})
        return Response({"items": rows[:25], "has_more": len(rows) > 25})


class ReceivingLookup(RetailLookup):
    @extend_schema(
        operation_id="retail_receiving_lookup",
        tags=["Retail"],
        request=ReceivingLookupSerializer,
        responses=OpenApiTypes.OBJECT,
    )
    def post(self, request, organization_id):
        return self.lookup(
            request,
            organization_id,
            ReceivingLookupSerializer,
            "SELECT platform.receiving_lookup(%s,%s,%s,%s,%s,%s,%s,%s)::text",
        )


class PayableQuerySerializer(s.Serializer):
    receipt_id = s.UUIDField(required=False)
    bucket = s.ChoiceField(
        choices=[
            "all",
            "unbilled",
            "open",
            "overdue",
            "settled",
            "supplier_credit_due",
        ],
        default="all",
    )
    search = s.CharField(max_length=128, allow_blank=True, default="")
    offset = s.IntegerField(min_value=0, max_value=2147483647, default=0)

    def validate(self, data):
        if "receipt_id" in data and (
            data["offset"] or data["search"] or data["bucket"] != "all"
        ):
            raise ValidationError("Look up a single receipt without filters.")
        return data


class PayableReview(NoStoreAPIView):
    """Search receipt and invoice positions or supply a receipt ID for its supporting entries."""

    parser_classes = [AccountingJSONParser]

    @extend_schema(
        operation_id="retail_payables",
        tags=["Retail"],
        request=PayableQuerySerializer,
        responses=OpenApiTypes.OBJECT,
    )
    def post(self, request, organization_id):
        query = strict_validate(PayableQuerySerializer, request.data)
        result = json_call(
            "SELECT platform.payable_review(%s,%s,%s,%s,%s,%s,%s,%s)::text",
            [
                *actor_arguments(request),
                organization_id,
                request_uuid(request),
                query["bucket"],
                query["search"],
                query["offset"],
                query.get("receipt_id"),
            ],
        )
        result["has_more"] = len(result["items"]) > 25
        result["items"] = result["items"][:25]
        return Response(result)


class ConfirmedReview(s.Serializer):
    confirmed = s.BooleanField()

    def validate_confirmed(self, value):
        if not value:
            raise ValidationError("Confirm the supporting document first.")
        return value


class BranchReceipt(ConfirmedReview, GoodsReceiptSerializer):
    pass


class ReviewedInvoiceSerializer(ConfirmedReview, SupplierInvoiceSerializer):
    pass


class ReviewedBalance(ConfirmedReview):
    expected_paid = AmountField()
    expected_credited = AmountField()


class ReviewedPaymentSerializer(ReviewedBalance, SupplierPaymentSerializer):
    pass


class ReviewedCreditSerializer(ReviewedBalance, SupplierCreditSerializer):
    pass


class CustomerInvoice(s.Serializer):
    customer_id = s.UUIDField()
    warehouse_id = s.UUIDField()
    total = PositiveAmountField()
    lines = RetailLineSerializer(many=True, min_length=1, max_length=100)

    def validate_lines(self, lines):
        if len({r["lot_id"] for r in lines}) != len(lines):
            raise ValidationError("Consolidate duplicate lots.")
        return lines


class PartialCheckoutSerializer(ConfirmedReview, CustomerInvoice):
    payments = PaymentInputSerializer(many=True, min_length=1, max_length=20)

    def validate_payments(self, payments):
        references = [
            (p["method"], p["external_reference"])
            for p in payments
            if p["external_reference"]
        ]
        if len(set(references)) != len(references):
            raise ValidationError("Duplicate payment reference.")
        return payments


class CounterOptions(RetailOptions):
    statement = "SELECT platform.counter_options(%s,%s,%s,%s,%s,%s)::text"


class CounterCustomersQuery(s.Serializer):
    resource = s.ChoiceField(choices=["customers"])
    search = s.CharField(max_length=128, allow_blank=True)
    offset = s.IntegerField(min_value=0, max_value=100000, default=0)


class CounterCustomers(NoStoreAPIView):
    parser_classes = [AccountingJSONParser]

    @extend_schema(
        operation_id="retail_counter_lookup",
        tags=["Retail"],
        request=CounterCustomersQuery,
        responses=OpenApiTypes.OBJECT,
    )
    def post(self, request, organization_id):
        query = strict_validate(CounterCustomersQuery, request.data)
        rows = json_call(
            "SELECT platform.counter_customers(%s,%s,%s,%s,%s,%s)::text",
            [
                *actor_arguments(request),
                organization_id,
                request_uuid(request),
                query["search"],
                query["offset"],
            ],
        )
        return Response({"items": rows[:25], "has_more": len(rows) > 25})


class CounterReceiptQuery(s.Serializer):
    sale_id = s.UUIDField(default=None)
    offset = s.IntegerField(min_value=0, max_value=100000, default=0)

    def validate(self, data):
        if data["sale_id"] and data["offset"]:
            raise ValidationError("Look up a single receipt without an offset.")
        return data


class CounterReceipts(NoStoreAPIView):
    @extend_schema(
        tags=["Retail"], parameters=[CounterReceiptQuery], responses=OpenApiTypes.OBJECT
    )
    def get(self, request, organization_id):
        query = strict_validate(CounterReceiptQuery, request.query_params)
        rows = json_call(
            "SELECT platform.counter_receipts(%s,%s,%s,%s,%s,%s)::text",
            [
                *actor_arguments(request),
                organization_id,
                request_uuid(request),
                query["sale_id"],
                query["offset"],
            ],
        )
        return Response({"items": rows[:10], "has_more": len(rows) > 10})


class CounterCheckout(PartialCheckoutSerializer):
    customer_id = s.UUIDField(default=None, allow_null=True)


class ReviewedCatalogueEdit(ConfirmedReview, CatalogueEdit):
    pass


class CounterInvoice(ConfirmedReview, CustomerInvoice):
    pass


class RetailResultSerializer(s.Serializer):
    catalogue_request_id = s.UUIDField(required=False)
    proposal_id = s.UUIDField(required=False)
    destination_warehouse_id = s.UUIDField(required=False)
    decision = s.ChoiceField(choices=["approve", "reject"], required=False)
    reason = s.CharField(required=False)
    balance_version = s.CharField(required=False)
    expected_on_hand = s.CharField(required=False)
    quantity = s.CharField(required=False)
    counter = s.BooleanField(required=False)
    supplier_id = s.UUIDField(required=False)
    customer_id = s.UUIDField(required=False)
    revision = s.IntegerField(required=False)
    branch_id = s.UUIDField(required=False)
    principal_id = s.UUIDField(required=False)
    invitation_id = s.UUIDField(required=False)
    return_id = s.UUIDField(required=False)
    refund_id = s.UUIDField(required=False)
    status = s.CharField(required=False)
    counted = s.CharField(required=False)
    variance = s.CharField(required=False)
    action = s.CharField()
    committed = s.BooleanField()
    replayed = s.BooleanField()
    product_id = s.UUIDField(required=False)
    variant_id = s.UUIDField(required=False)
    sku = s.CharField(required=False)
    lot_id = s.UUIDField(required=False)
    operation_id = s.UUIDField(required=False)
    warehouse_id = s.UUIDField(required=False)
    sale_id = s.UUIDField(required=False)
    payment_count = s.IntegerField(required=False)
    receipt_id = s.UUIDField(required=False)
    purchase_order_id = s.UUIDField(required=False)
    invoice_id = s.UUIDField(required=False)
    payment_id = s.UUIDField(required=False)
    credit_id = s.UUIDField(required=False)
    outstanding = s.CharField(required=False)
    recoverable = s.CharField(required=False)
    receipt_number = s.CharField(required=False)
    total = s.CharField(required=False)


class ResolveSerializer(s.Serializer):
    """Return the committed outcome, or close an unseen key against late delivery."""


def endpoint(action, serializer, *, operation=None, commercial=False):
    statement = (
        "SELECT platform.payable_command(%s,%s,%s,%s,%s,%s,%s::jsonb)::text"
        if action in {"invoice", "supplier_payment", "supplier_credit"}
        else "SELECT platform.retail_command(%s,%s,%s,%s,%s,%s,%s::jsonb)::text"
    )

    if action in {"counter_resolve", "branch_receipt"}:
        statement = (
            "SELECT platform.receiving_command(%s,%s,%s,%s,%s,%s,%s::jsonb)::text"
        )
    elif action in {"propose_product", "review_product"}:
        statement = (
            "SELECT platform.product_request_command(%s,%s,%s,%s,%s,%s,%s::jsonb)::text"
        )
    elif action in {
        "branch_transfer",
        "propose_count",
        "review_count",
    }:
        statement = (
            "SELECT platform.branch_stock_command(%s,%s,%s,%s,%s,%s,%s::jsonb)::text"
        )
    elif action == "partial_checkout" or action.startswith("counter_"):
        statement = "SELECT platform.reviewed_sale(%s,%s,%s,%s,%s,%s,%s::jsonb)::text"
    elif action == "catalogue_edit":
        statement = "SELECT platform.catalogue_edit(%s,%s,%s,%s,%s,%s,%s::jsonb)::text"
    elif commercial:
        statement = "SELECT platform.operations_command(%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb)::text"

    class RetailView(NoStoreAPIView):
        parser_classes = [AccountingJSONParser]

        @extend_schema(
            operation_id="retail_" + (operation or action),
            tags=["Retail"],
            parameters=[
                OpenApiParameter(
                    "Retail-Actor", OpenApiTypes.UUID, OpenApiParameter.HEADER
                ),
                OpenApiParameter(
                    "Idempotency-Key",
                    OpenApiTypes.UUID,
                    OpenApiParameter.HEADER,
                    required=True,
                ),
            ],
            request=serializer
            if action not in {"resolve", "counter_resolve"}
            else {
                "application/json": {"type": "object", "additionalProperties": False}
            },
            responses={
                200: RetailResultSerializer,
                201: RetailResultSerializer,
                400: ErrorSerializer,
                403: ErrorSerializer,
                409: ErrorSerializer,
                503: ErrorSerializer,
            },
        )
        def post(self, request, organization_id):
            try:
                key = UUID(request.headers.get("Idempotency-Key", ""))
            except ValueError as exc:
                raise ValidationError("A UUID Idempotency-Key is required.") from exc
            actor = request.headers.get("Retail-Actor")
            if actor is not None and actor != str(request.user.pk):
                raise PermissionDenied("Account changed. Sign in again.")
            payload = strict_validate(serializer, request.data)
            correlation = request_uuid(request)
            extra = []
            if commercial:
                credentials = {}
                if action == "invite":
                    tokens = onboarding.prepare_invitation(request)
                    credentials = onboarding.invitation_credentials(tokens)
                extra.append(encode_payload(credentials))
            result = execute_command(
                domain="retail",
                action=action,
                request_id=correlation,
                statement=statement,
                parameters=[
                    *actor_arguments(request),
                    organization_id,
                    correlation,
                    key,
                    action,
                    encode_payload(payload),
                    *extra,
                ],
            )
            if action == "invite" and not result["replayed"]:
                onboarding.send_invitation(payload["email"], tokens, result)
                result.pop("activation_required", None)
            return Response(
                result,
                status=200
                if result["replayed"] or action in {"resolve", "counter_resolve"}
                else 201,
            )

    return RetailView.as_view()


urlpatterns = [
    path("counter/options/", CounterOptions.as_view()),
    path("counter/receiving/", ReceivingLookup.as_view()),
    path("counter/supplier-receipts/", endpoint("branch_receipt", BranchReceipt)),
    path("counter/lookup/", CounterCustomers.as_view()),
    path("counter/receipts/", CounterReceipts.as_view()),
    path("counter/checkout/", endpoint("counter_checkout", CounterCheckout)),
    path(
        "counter/operations/partial_checkout/",
        endpoint("counter_partial_checkout", PartialCheckoutSerializer),
    ),
    path(
        "counter/operations/customer_invoice/",
        endpoint("counter_customer_invoice", CounterInvoice),
    ),
    path("counter/resolve/", endpoint("counter_resolve", ResolveSerializer)),
    path("payables/", PayableReview.as_view()),
    path("supplier-invoices/", endpoint("invoice", ReviewedInvoiceSerializer)),
    path("supplier-payments/", endpoint("supplier_payment", ReviewedPaymentSerializer)),
    path("supplier-credits/", endpoint("supplier_credit", ReviewedCreditSerializer)),
    path("options/", RetailOptions.as_view()),
    path(
        "operations/catalogue_edit/", endpoint("catalogue_edit", ReviewedCatalogueEdit)
    ),
    path("products/", endpoint("product", RetailProductSerializer)),
    path("warehouses/", endpoint("warehouse", WarehouseCreateSerializer)),
    path("receipts/", endpoint("receipt", ReceiptSerializer)),
    path("lookup/", RetailLookup.as_view()),
    path(
        "supplier-receipts/",
        endpoint("receipt", GoodsReceiptSerializer, operation="supplier_receipt"),
    ),
    path(
        "operations/partial_checkout/",
        endpoint("partial_checkout", PartialCheckoutSerializer),
    ),
    path("checkout/", endpoint("checkout", RetailCheckoutSerializer)),
    path("resolve/", endpoint("resolve", ResolveSerializer)),
]


urlpatterns.append(path("register/", Register.as_view()))
for name, contract in {
    "propose_product": ProposeProduct,
    "review_product": ReviewProduct,
    "branch_transfer": BranchTransfer,
    "propose_count": ProposeCount,
    "review_count": ReviewCount,
}.items():
    reviewed = type(
        "Reviewed" + name.title().replace("_", "") + "Serializer",
        (ConfirmedReview, contract),
        {},
    )
    prefix = "" if name in {"review_count", "review_product"} else "counter/"
    urlpatterns.append(path(f"{prefix}operations/{name}/", endpoint(name, reviewed)))
for name, contract in {**COMMANDS, "customer_invoice": CustomerInvoice}.items():
    reviewed = type(
        "Reviewed" + name.title().replace("_", "") + "Serializer",
        (ConfirmedReview, contract),
        {},
    )
    urlpatterns.append(
        path(f"operations/{name}/", endpoint(name, reviewed, commercial=True))
    )
