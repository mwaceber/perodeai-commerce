import re
from uuid import UUID

from django.urls import path
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers as s
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.accounting.views import AccountingJSONParser
from apps.accounts.security import enforce_rate, request_uuid
from apps.accounts.views import NoStoreAPIView, PublicAuthView
from apps.insights.catalogue import budget_filter
from apps.integrity.transactions import execute_command, strict_validate
from apps.inventory.serializers import QuantityField, UnitCostField
from apps.sales.serializers import AmountField, PositiveAmountField
from apps.tenancy.onboarding import actor_arguments, encode_payload, json_call

from . import billpay
from .fiscal import FiscalPreview


class ShopCatalog(s.Serializer):
    search = s.CharField(max_length=100, allow_blank=True, default="")
    offset = s.IntegerField(min_value=0, max_value=100000, default=0)
    campaign = s.CharField(max_length=32, allow_blank=True, default="")


class ShopTicket(s.Serializer):
    ticket = s.UUIDField(write_only=True)

    def validate_ticket(self, ticket):
        if ticket.version != 4:
            raise ValidationError("Use a random UUID.")
        return ticket


class StoreLine(s.Serializer):
    id = s.UUIDField()
    quantity = QuantityField()
    price = UnitCostField()


class WebOrder(ShopTicket):
    buyer = s.CharField(max_length=100)
    phone = s.RegexField(r"^[+]?[0-9]{9,15}$")
    address = s.CharField(max_length=300, allow_blank=True, default="")
    lines = StoreLine(many=True, min_length=1, max_length=50)
    currency = s.RegexField(r"^[A-Z]{3}$")
    total = PositiveAmountField()
    revision = s.IntegerField(min_value=1)
    campaign = s.CharField(max_length=32, allow_blank=True, default="")
    consent = s.BooleanField(default=False)
    confirmed = s.BooleanField()

    def validate_lines(self, rows):
        if len({r["id"] for r in rows}) != len(rows):
            raise ValidationError("Combine duplicate items.")
        return rows


# Drop declared automated traffic at collection. Do not store user agents
# or use them to infer identity. This cannot identify disguised automation.
AUTOMATED_VISIT = re.compile(
    r"(?:bot\b|crawler|spider|slurp|facebookexternalhit|previewservice|lighthouse|"
    r"^curl/|^wget/|^python-requests/|^go-http-client/)",
    re.IGNORECASE,
)


class ShopEvent(s.Serializer):
    kind = s.ChoiceField(choices=["view", "cart"])
    visitor = s.UUIDField()
    campaign = s.RegexField(r"^[A-Z0-9_-]{1,32}$")
    consent = s.BooleanField()


def public_view(action, contract):
    class PublicStore(PublicAuthView):
        parser_classes = [AccountingJSONParser]

        @extend_schema(
            operation_id="store_" + action,
            tags=["Store"],
            request=contract,
            responses=OpenApiTypes.OBJECT,
        )
        def post(self, request, shop):
            enforce_rate(
                request._request,
                action="store-" + action,
                ip_limit=15 if action == "order" else 180,
                window_seconds=900,
            )
            data = strict_validate(contract, request.data)
            if action == "event":
                if not data["consent"]:
                    raise ValidationError("Visit measurement requires consent.")
                if AUTOMATED_VISIT.search(request.headers.get("User-Agent", "")):
                    return Response({"recorded": False})
            term, ceiling, currency = (
                budget_filter(data.get("search", ""))
                if action == "catalog"
                else ("", None, None)
            )
            if ceiling is not None:
                result = json_call(
                    "SELECT platform.catalog_below(%s,%s::jsonb,%s,%s)::text",
                    [shop, encode_payload(data | {"search": term}), ceiling, currency],
                )
            else:
                result = json_call(
                    "SELECT platform.shop_public(%s,%s,%s::jsonb)::text",
                    [shop, action, encode_payload(data)],
                )
            if action == "catalog":
                result["has_more"] = len(result["items"]) > 24
                result["items"] = result["items"][:24]
            return Response(result)

    return PublicStore.as_view()


class ShopQuery(s.Serializer):
    section = s.ChoiceField(
        choices=["settings", "orders", "campaigns", "unsettled", "watch"]
    )
    offset = s.IntegerField(min_value=0, max_value=100000, default=0)
    order_id = s.UUIDField(default=None)


class ShopRead(NoStoreAPIView):
    @extend_schema(
        operation_id="store_manage",
        tags=["Store"],
        request=ShopQuery,
        responses=OpenApiTypes.OBJECT,
    )
    def post(self, request, organization_id):
        q = strict_validate(ShopQuery, request.data)
        sql = "SELECT platform.shop_read(%s,%s,%s,%s,%s,%s,%s)::text"
        if q["section"] in ("orders", "unsettled", "watch"):
            sql = "SELECT platform.bill_review(%s,%s,%s,%s,%s,%s,%s)::text"
        result = json_call(
            sql,
            [
                *actor_arguments(request),
                organization_id,
                request_uuid(request),
                q["section"],
                q["offset"],
                q["order_id"],
            ],
        )
        if q["section"] == "settings":
            return Response({**result, "billpay": billpay.enabled(organization_id)})
        return Response({"items": result[:50], "has_more": len(result) > 50})


class StoreReview(s.Serializer):
    confirmed = s.BooleanField()

    def validate_confirmed(self, value):
        if not value:
            raise ValidationError("Review required.")
        return value


class ShopPublish(StoreReview):
    revision = s.IntegerField(min_value=0)
    warehouse_id = s.UUIDField()
    introduction = s.CharField(max_length=300, allow_blank=True)
    published = s.BooleanField()
    delivery = s.BooleanField()


class CampaignReview(StoreReview):
    code = s.RegexField(r"^[A-Z0-9_-]{1,32}$")


class ShopCampaign(CampaignReview):
    revision = s.IntegerField(min_value=0)
    title = s.CharField(max_length=120)
    active = s.BooleanField()


class ShopSpend(CampaignReview):
    amount = PositiveAmountField()


class OrderReview(StoreReview):
    order_id = s.UUIDField()


class FulfilOrder(OrderReview):
    state = s.ChoiceField(
        choices=["accepted", "cancelled", "ready", "dispatched", "fulfilled"]
    )


class FiscalRecord(OrderReview):
    reference = s.CharField(max_length=100)


class BillCollection(OrderReview):
    payment = s.CharField(max_length=128)
    method = s.ChoiceField(choices=["mobile_money", "bank_transfer"])


class SettlementLine(s.Serializer):
    order_id = s.UUIDField()
    method = s.ChoiceField(choices=["mobile_money", "bank_transfer"])
    reference = s.CharField(max_length=128)
    currency = s.RegexField(r"^[A-Z]{3}$")
    gross = PositiveAmountField()
    net = AmountField()
    fee = AmountField()
    settled_on = s.DateField()


class SettlementBatch(StoreReview):
    entries = SettlementLine(many=True, min_length=1, max_length=100)


def manager(action, contract):
    class ShopWrite(NoStoreAPIView):
        parser_classes = [AccountingJSONParser]

        @extend_schema(
            operation_id="store_" + action,
            tags=["Store"],
            request=contract,
            responses=OpenApiTypes.OBJECT,
            parameters=[
                OpenApiParameter(
                    name, OpenApiTypes.UUID, OpenApiParameter.HEADER, required=True
                )
                for name in ("Retail-Actor", "Idempotency-Key")
            ],
        )
        def post(self, request, organization_id):
            if request.headers.get("Retail-Actor") != str(request.user.pk):
                raise PermissionDenied()
            try:
                key = UUID(request.headers.get("Idempotency-Key", ""))
            except ValueError as exc:
                raise ValidationError("UUID required.") from exc
            body = strict_validate(contract, request.data)
            correlation = request_uuid(request)
            args = [
                *actor_arguments(request),
                organization_id,
                correlation,
                key,
                action,
                encode_payload(body),
            ]
            sql = "SELECT platform.shop_command(%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb)::text"
            evidence = {}
            if action in ("sync", "reverse"):
                sql = "SELECT platform.bill_command(%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb)::text"
            if action in ("bill", "collect", "sync"):
                # Never hold an organization lock across a provider request.
                preflight = json_call(sql, [*args, None])
                if preflight.get("replayed"):
                    return Response(preflight)
                evidence = billpay.evidence(organization_id, action, preflight, body)
            result = execute_command(
                domain="retail",
                action="shop_" + action,
                request_id=correlation,
                statement=sql,
                parameters=[*args, encode_payload(evidence)],
            )
            return Response(result, status=200 if result["replayed"] else 201)

    return ShopWrite.as_view()


public_urls = [
    path(name + "/", public_view(name, contract))
    for name, contract in {
        "catalog": ShopCatalog,
        "track": ShopTicket,
        "order": WebOrder,
        "event": ShopEvent,
    }.items()
]
urlpatterns = [
    path("fiscal-preview/", FiscalPreview.as_view()),
    path("review/", ShopRead.as_view()),
] + [
    path(name + "/", manager(name, contract))
    for name, contract in {
        "publish": ShopPublish,
        "campaign": ShopCampaign,
        "spend": ShopSpend,
        "fulfil": FulfilOrder,
        "fiscal": FiscalRecord,
        "sync": OrderReview,
        "reverse": OrderReview,
        "bill": OrderReview,
        "collect": BillCollection,
        "settlements": SettlementBatch,
    }.items()
]
