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

from .metrics import analyze, sentiment, topic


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
    text = serializers.CharField(max_length=500, required=False)

    def validate(self, attrs):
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
            statement="SELECT analytics.record_feedback(%s,%s,%s,%s,%s,%s::jsonb)::text",
            parameters=[*context(request, organization_id), key, encode_payload(data)],
        )
        return Response(result, status=200 if result["replayed"] else 201)


class Overview(NoStoreAPIView):
    @extend_schema(tags=["Insights"], responses=OpenApiTypes.OBJECT)
    def get(self, request, organization_id):
        features = json_call(
            "SELECT analytics.qualified_features(%s,%s,%s,%s)::text",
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
        matches = json_call(
            "SELECT analytics.find_products(%s,%s,%s,%s,%s)::text",
            [*context(request, organization_id), phrase],
        )
        sw = data["language"] == "sw"
        answer = (
            "Hakuna bidhaa inayolingana."
            if sw
            else "No matching priced products found."
        )
        if matches:
            rows = [
                f"{m['product']} · {m['variant']} · {m['currency']} {m['price']} · {m['available']} {m['unit_code']}"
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
