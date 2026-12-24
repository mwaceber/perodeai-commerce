import logging
import re
from decimal import Decimal
from uuid import UUID

from django.utils.crypto import salted_hmac
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from apps.accounting.views import AccountingJSONParser
from apps.accounts.security import request_uuid
from apps.accounts.views import NoStoreAPIView
from apps.integrity.transactions import execute_command, strict_validate
from apps.tenancy.onboarding import actor_arguments, encode_payload, json_call

from .catalogue import budget_filter
from .forecast import sku_forecast
from .metrics import analyze, ratio, review_signals, sentiment, topic


def context(request, org):
    return [*actor_arguments(request), org, request_uuid(request)]


class ChannelEventSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(
        choices=["view", "cart", "spend", "attribution", "review"]
    )
    channel = serializers.ChoiceField(
        choices=["web", "store", "whatsapp", "social", "marketplace"]
    )
    campaign = serializers.RegexField(r"^[A-Z0-9_-]{1,32}$", required=False)
    consent = serializers.BooleanField()
    sale_id = serializers.UUIDField(required=False)
    amount = serializers.DecimalField(
        max_digits=22, decimal_places=2, min_value=Decimal("0.01"), required=False
    )
    text = serializers.CharField(max_length=500, required=False, write_only=True)
    language = serializers.ChoiceField(choices=["en", "sw", "mixed"], required=False)

    def validate(self, attrs):
        if "language" in attrs and attrs["kind"] != "review":
            raise ValidationError("Language is for reviews only.")
        if attrs["consent"] is not True:
            raise ValidationError("Consent is required.")
        for kind, field in (
            ("review", "text"),
            ("spend", "amount"),
            ("attribution", "sale_id"),
        ):
            if (attrs["kind"] == kind) != (field in attrs):
                raise ValidationError({field: f"Required exclusively for {kind}."})
        return attrs


class EventResultSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    replayed = serializers.BooleanField()


class Events(NoStoreAPIView):
    parser_classes = [AccountingJSONParser]

    @extend_schema(
        tags=["Insights"],
        request=ChannelEventSerializer,
        parameters=[
            OpenApiParameter(
                "Idempotency-Key",
                OpenApiTypes.UUID,
                OpenApiParameter.HEADER,
                required=True,
            )
        ],
        responses={200: EventResultSerializer, 201: EventResultSerializer},
    )
    def post(self, request, organization_id):
        try:
            key = UUID(request.headers.get("Idempotency-Key", ""))
        except ValueError as exc:
            raise ValidationError("A UUID Idempotency-Key is required.") from exc
        data = strict_validate(ChannelEventSerializer, request.data)
        if data["kind"] == "review":
            # Retain a category and a key-scoped retry fingerprint, never raw text.
            review = data.pop("text")
            scores = sentiment([review])
            data["signals"] = review_signals(review)
            data["topic"] = topic(review)
            data["sentiment"] = next(
                label
                for label in ("positive", "negative", "uncertain")
                if scores[label]
            )
            data["digest"] = salted_hmac(
                f"review:{organization_id}:{key}", review, algorithm="sha256"
            ).hexdigest()
        result = execute_command(
            domain="insights",
            action=data["kind"],
            request_id=request_uuid(request),
            statement="SELECT analytics.record_signals(%s,%s,%s,%s,%s,%s::jsonb)::text",
            parameters=[*context(request, organization_id), key, encode_payload(data)],
        )
        return Response(result, status=200 if result["replayed"] else 201)


class Overview(NoStoreAPIView):
    @extend_schema(tags=["Insights"], responses=OpenApiTypes.OBJECT)
    def get(self, request, organization_id):
        features = json_call(
            "SELECT analytics.buyer_features(%s,%s,%s,%s)::text",
            context(request, organization_id),
        )
        limited = []
        for name in ("customers", "stock", "channels", "journeys"):
            if len(features[name]) > 500:
                limited.append(name)
                features[name] = features[name][:500]
        result = analyze(features)
        result["quality"]["limited_to_500_rows"] = limited
        result["quality"]["missing_prices"] = sum(
            x["price"] is None for x in features["stock"]
        )
        result["demand"]["basis"] = (
            "Complete local days only. Original checkouts before later returns. Up to 371 days."
        )
        result["checkout_history"] = features["days"][-7:]
        result.update({k: features[k] for k in ("currency", "date", "today")})
        # Emit only aggregate quality flags. No customer IDs, text or monetary values.
        logging.getLogger("perodeai.insights").info(
            "insights.coverage",
            extra={
                "insufficient_products": sum(
                    not item["count"] for item in result["qualification"]["checks"]
                ),
                "inconsistent_funnels": result["quality"]["inconsistent_funnels"],
                "limited_sections": len(limited),
                "gap_days": result["quality"]["gap_days_assumed_zero"],
            },
        )
        return Response(result)


class ProductQuerySerializer(serializers.Serializer):
    query = serializers.CharField(min_length=2, max_length=100)
    previous = serializers.CharField(max_length=100, required=False)
    language = serializers.ChoiceField(choices=["en", "sw"], default="en")


class AssistantResultSerializer(serializers.Serializer):
    answer = serializers.CharField()
    products = serializers.ListField(child=serializers.DictField())
    context = serializers.CharField()
    recommendation = serializers.CharField(allow_null=True)
    checkout_requires_confirmation = serializers.BooleanField()


class Assistant(NoStoreAPIView):
    """Retrieve current tenant offers and hand off to separate confirmed checkout."""

    parser_classes = [JSONParser]

    @extend_schema(
        tags=["Insights"],
        request=ProductQuerySerializer,
        responses=AssistantResultSerializer,
    )
    def post(self, request, organization_id):
        data = strict_validate(ProductQuerySerializer, request.data)
        # The client carries only the last search phrase. Always retrieve prices
        # again under the current tenant. Never accept prior product facts.
        follow = data["query"].casefold().strip(" ?") in (
            "cheapest",
            "compare",
            "in stock",
            "available",
            "nafuu",
            "linganisha",
            "zilizopo",
            "bei rahisi",
        )
        phrase = re.sub(
            r"^(?:bei ya|tafuta|ninahitaji|mnayo|price of|find|show me|do you have)\s+",
            "",
            data.get("previous", data["query"]) if follow else data["query"],
            flags=re.I,
        ).rstrip(" ?")
        if len(phrase) < 2:
            raise ValidationError("Enter a product name or SKU.")
        term, ceiling, currency = budget_filter(phrase)
        if ceiling is None:
            matches = json_call(
                "SELECT analytics.find_products(%s,%s,%s,%s,%s)::text",
                [*context(request, organization_id), phrase],
            )
        else:
            matches = json_call(
                "SELECT analytics.products_below(%s,%s,%s,%s,%s,%s,%s)::text",
                [*context(request, organization_id), term, ceiling, currency],
            )
        sw = data["language"] == "sw"
        answer = (
            "Hakuna bidhaa inayolingana. Badili jina, SKU au bei."
            if sw
            else "No matching priced products found. Change the name, SKU or budget."
        )
        if matches:
            rows = [
                f"{m['product']} · {m['variant']} · {m['sku']} · {m['currency']} {m['price']} · {m['available']} {m['unit_code']}"
                for m in matches
            ]
            answer = (
                (
                    "Bei na kiasi kinachopatikana"
                    if sw
                    else "Current price and availability"
                )
                + "\n"
                + "\n".join(rows)
            )
        available = [
            m
            for m in matches
            if Decimal(m["available"]) > 0 and Decimal(m["price"]) > 0
        ]
        pick = None
        if available and len({m["unit_code"] for m in available}) == 1:
            pick = min(available, key=lambda m: Decimal(m["price"]))["sku"]
            answer += (
                "\nBei ya chini kati ya bidhaa zilizopo hapa · "
                if sw
                else "\nLowest price among these available matches · "
            ) + pick
        return Response(
            {
                "answer": answer,
                "products": matches,
                "context": phrase,
                "recommendation": pick,
                "checkout_requires_confirmation": True,
            }
        )


class TradingDayQuery(serializers.Serializer):
    date = serializers.DateField()
    branch = serializers.UUIDField(required=False)
    offset = serializers.IntegerField(min_value=0, max_value=1000000, default=0)


class TradingDay(NoStoreAPIView):
    @extend_schema(
        tags=["Insights"],
        parameters=[TradingDayQuery],
        responses=OpenApiTypes.OBJECT,
        description=(
            "Current net positions for completed sales on a business-local date. "
            "Amounts are decimal strings. Recorded tender includes later payments "
            "less refunds and does not establish external verification. "
            "Totals cover all matches. Receipts include stock movements, newest "
            "20 receipts first, paginated by offset. Tender and store statement totals "
            "use their own dates. Provider state and customer and supplier balances "
            "are current. Payment exceptions show at most 20 rows. Books are "
            "organization-wide and omitted as null when filtered by branch or disabled."
        ),
    )
    def get(self, request, organization_id):
        query = TradingDayQuery(data=request.query_params)
        if set(request.query_params) - query.fields.keys() or any(
            len(values) != 1 for _, values in request.query_params.lists()
        ):
            raise ValidationError("Invalid report filters.")
        query.is_valid(raise_exception=True)
        filters = query.validated_data
        return Response(
            json_call(
                "SELECT analytics.day_review(%s,%s,%s,%s,%s,%s,%s)::text",
                [
                    *context(request, organization_id),
                    filters["date"],
                    filters.get("branch"),
                    filters["offset"],
                ],
            )
        )


class ForecastQuery(serializers.Serializer):
    sku = serializers.RegexField(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$", required=False)
    variant_id = serializers.UUIDField(required=False)
    branch = serializers.UUIDField(required=False)

    def validate(self, data):
        if ("sku" in data) == ("variant_id" in data):
            raise ValidationError("Choose one SKU or variant.")
        return data


class Forecast(NoStoreAPIView):
    parser_classes = [AccountingJSONParser]

    @extend_schema(
        tags=["Insights"],
        request=ForecastQuery,
        responses={200: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT},
        description=(
            "Read one active SKU across all branches or in the selected branch. "
            "364 completed business-local dates. Units and original checkout sales "
            "before later returns. Forecasts cover seven dates from today. "
            "Decimal strings. Availability is reconstructed from inventory movements, "
            "reservations and lot expiry. Missing uploads cannot be detected."
        ),
    )
    def post(self, request, organization_id):
        data = strict_validate(ForecastQuery, request.data)
        features = json_call(
            "SELECT analytics.sku_history(%s,%s,%s,%s,%s,%s,%s)::text",
            [
                *context(request, organization_id),
                data.get("sku"),
                data.get("variant_id"),
                data.get("branch"),
            ],
        )
        if not features:
            return Response({"error": {"code": "item_unavailable"}}, status=404)
        return Response(features | sku_forecast(features["history"], features["date"]))


class JourneyQuery(serializers.Serializer):
    days = serializers.ChoiceField(choices=[7, 30, 90, 365])


class JourneyReview(NoStoreAPIView):
    parser_classes = [AccountingJSONParser]

    @extend_schema(
        tags=["Insights"],
        request=JourneyQuery,
        responses=OpenApiTypes.OBJECT,
        description="Campaign visit counts by first recorded event, including today so far. Up to 500 campaigns ordered by visit count. No visitor or purchase identifiers.",
    )
    def post(self, request, organization_id):
        query = strict_validate(JourneyQuery, request.data)
        data = json_call(
            "SELECT analytics.journey_review(%s,%s,%s,%s,%s)::text",
            [*context(request, organization_id), query["days"]],
        )
        rows = data["campaigns"]
        data["limited"] = len(rows) > 500
        data["campaigns"] = rows[:500]
        for row in data["campaigns"]:
            row["progress_pct"] = ratio(row["progressed"] * 100, row["views"])
        return Response(data)


class ReviewQuery(serializers.Serializer):
    language = serializers.ChoiceField(
        choices=["all", "unknown", "en", "sw", "mixed"], default="all"
    )
    topic = serializers.ChoiceField(
        choices=["all", "price", "quality", "service", "delivery", "other"],
        default="all",
    )
    offset = serializers.IntegerField(min_value=0, max_value=100000, default=0)


class ReviewQueue(NoStoreAPIView):
    parser_classes = [AccountingJSONParser]

    @extend_schema(
        tags=["Insights"],
        request=ReviewQuery,
        responses=OpenApiTypes.OBJECT,
        description="Last 60 business-local dates including today. Aggregate sentiment after corrections and 20 review signals per page. No original text or contact information.",
    )
    def post(self, request, organization_id):
        query = strict_validate(ReviewQuery, request.data)
        data = json_call(
            "SELECT analytics.review_queue(%s,%s,%s,%s,%s,%s,%s)::text",
            [
                *context(request, organization_id),
                query["language"],
                query["topic"],
                query["offset"],
            ],
        )
        data["has_more"] = len(data["items"]) > 20
        data["items"] = data["items"][:20]
        for item in data["items"]:
            signals = item.pop("signals")
            item["cues"] = (
                None
                if signals is None
                else [
                    name
                    for bit, name in enumerate(("positive", "negative", "negation"))
                    if signals & (1 << bit)
                ]
            )
        return Response(data)


class ReviewDecision(serializers.Serializer):
    event_id = serializers.UUIDField()
    revision = serializers.IntegerField(min_value=0, max_value=2147483646)
    review_label = serializers.ChoiceField(
        choices=["positive", "negative", "uncertain"]
    )
    confirmed = serializers.BooleanField()

    def validate_confirmed(self, value):
        if not value:
            raise ValidationError("Review and confirm the classification.")
        return value


class ClassifyReview(NoStoreAPIView):
    parser_classes = [AccountingJSONParser]

    @extend_schema(
        tags=["Insights"],
        request=ReviewDecision,
        parameters=[
            OpenApiParameter(
                "Idempotency-Key",
                OpenApiTypes.UUID,
                OpenApiParameter.HEADER,
                required=True,
            )
        ],
        responses={200: OpenApiTypes.OBJECT, 201: OpenApiTypes.OBJECT},
        description="Append a human classification at the expected revision. Independent of consent, enrollment and messaging.",
    )
    def post(self, request, organization_id):
        data = strict_validate(ReviewDecision, request.data)
        try:
            key = UUID(request.headers.get("Idempotency-Key", ""))
        except ValueError as exc:
            raise ValidationError("A UUID Idempotency-Key is required.") from exc
        result = execute_command(
            domain="insights",
            action="classify_review",
            request_id=request_uuid(request),
            statement="SELECT analytics.classify_review(%s,%s,%s,%s,%s,%s,%s,%s)::text",
            parameters=[
                *context(request, organization_id),
                key,
                data["event_id"],
                data["revision"],
                data["review_label"],
            ],
        )
        return Response(result, status=200 if result["replayed"] else 201)


class ChannelQuery(serializers.Serializer):
    source = serializers.ChoiceField(
        choices=["web", "store", "whatsapp", "social", "marketplace", "unattributed"]
    )
    campaign = serializers.RegexField(r"^[A-Z0-9_-]{0,32}$", allow_blank=True)
    records = serializers.ChoiceField(choices=["receipts", "spend"])
    offset = serializers.IntegerField(min_value=0, max_value=100000, default=0)

    def validate(self, attrs):
        if attrs["source"] == "unattributed" and (
            attrs["campaign"] or attrs["records"] == "spend"
        ):
            raise ValidationError("Unattributed receipts cannot have campaign spend.")
        return attrs


class ChannelRecords(NoStoreAPIView):
    parser_classes = [AccountingJSONParser]

    @extend_schema(
        tags=["Insights"],
        request=ChannelQuery,
        responses=OpenApiTypes.OBJECT,
        description="All-time totals and up to 20 completed receipts or spend entries for one channel and exact campaign, newest first. Local timestamps. No customer or visit identifiers.",
    )
    def post(self, request, organization_id):
        query = strict_validate(ChannelQuery, request.data)
        return Response(
            json_call(
                "SELECT analytics.channel_records(%s,%s,%s,%s,%s,%s,%s,%s)::text",
                [
                    *context(request, organization_id),
                    query["source"],
                    query["campaign"],
                    query["records"],
                    query["offset"],
                ],
            )
        )


class BuyerHistoryQuery(serializers.Serializer):
    customer_id = serializers.UUIDField()
    offset = serializers.IntegerField(min_value=0, max_value=100000, default=0)


class BuyerHistory(NoStoreAPIView):
    parser_classes = [AccountingJSONParser]

    @extend_schema(
        tags=["Insights"],
        request=BuyerHistoryQuery,
        responses=OpenApiTypes.OBJECT,
        description="Up to 20 local purchase dates, newest first. Completed receipt counts and net spend after current credits. No contact data or outreach permission.",
    )
    def post(self, request, organization_id):
        query = strict_validate(BuyerHistoryQuery, request.data)
        return Response(
            json_call(
                "SELECT analytics.buyer_history(%s,%s,%s,%s,%s,%s)::text",
                [
                    *context(request, organization_id),
                    query["customer_id"],
                    query["offset"],
                ],
            )
        )


class InboundQuery(serializers.Serializer):
    variant_id = serializers.UUIDField()
    offset = serializers.IntegerField(min_value=0, max_value=100000, default=0)


class InboundOrder(serializers.Serializer):
    order_id = serializers.UUIDField()
    expected = serializers.DateField()
    supplier = serializers.CharField()
    branch = serializers.CharField()
    warehouse = serializers.CharField()
    ordered = serializers.CharField()
    received = serializers.CharField()
    remaining = serializers.CharField()


class InboundSummary(serializers.Serializer):
    date = serializers.DateField()
    sku = serializers.CharField()
    unit_code = serializers.CharField()
    pending_orders = serializers.IntegerField()
    next_delivery = serializers.DateField(allow_null=True)
    pending_units = serializers.CharField()
    late_units = serializers.CharField()
    items = InboundOrder(many=True)


class InboundOrders(NoStoreAPIView):
    parser_classes = [AccountingJSONParser]

    @extend_schema(
        tags=["Insights"],
        request=InboundQuery,
        responses=InboundSummary,
        description="All-branch outstanding orders for an active SKU. Totals cover every page. Returns up to 20 rows by expected date and order ID.",
    )
    def post(self, request, organization_id):
        query = strict_validate(InboundQuery, request.data)
        return Response(
            json_call(
                "SELECT analytics.inbound_orders(%s,%s,%s,%s,%s,%s)::text",
                [
                    *context(request, organization_id),
                    query["variant_id"],
                    query["offset"],
                ],
            )
        )
