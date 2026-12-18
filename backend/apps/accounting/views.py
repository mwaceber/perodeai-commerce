from decimal import Decimal, InvalidOperation
from uuid import UUID

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import ParseError, ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.response import Response
from rest_framework.utils import json

from apps.accounts.serializers import ErrorSerializer
from apps.accounts.views import NoStoreAPIView
from apps.integrity.transactions import strict_validate

from . import serializers as s
from . import services


class AccountingJSONParser(JSONParser):
    def parse(self, stream, media_type=None, parser_context=None):
        # Avoid rounding JSON numeric literals to binary floats before validation.
        try:
            return json.load(stream, parse_float=Decimal)
        except (ValueError, InvalidOperation, RecursionError) as exc:
            raise ParseError("Invalid accounting JSON.") from exc


def command_view(action, serializer_class):
    class AccountingCommandView(NoStoreAPIView):
        parser_classes = [AccountingJSONParser]

        @extend_schema(
            operation_id="accounting_" + action.replace(".", "_"),
            tags=["Accounting"],
            parameters=[
                OpenApiParameter(
                    name="Idempotency-Key",
                    type=OpenApiTypes.UUID,
                    location=OpenApiParameter.HEADER,
                    required=True,
                )
            ],
            request=(
                {"application/json": {"type": "object", "additionalProperties": False}}
                if action == "enable"
                else serializer_class
            ),
            responses={
                200: s.AccountingResultSerializer,
                201: s.AccountingResultSerializer,
                400: ErrorSerializer,
                403: ErrorSerializer,
                409: ErrorSerializer,
                503: ErrorSerializer,
            },
        )
        def post(self, request, organization_id):
            try:
                key = UUID(request.headers.get("Idempotency-Key", ""))
            except (ValueError, TypeError) as exc:
                raise ValidationError(
                    {"idempotency_key": ["A valid UUID header is required."]}
                ) from exc

            payload = strict_validate(serializer_class, request.data)
            result = services.accounting_command(
                request, organization_id, key, action, payload
            )
            return Response(result, status=200 if result["replayed"] else 201)

    return AccountingCommandView


def read_view(resource, serializer_class):
    class AccountingReadView(NoStoreAPIView):
        @extend_schema(
            operation_id="accounting_read_" + resource,
            tags=["Accounting"],
            parameters=[s.AccountingQuerySerializer],
            responses={
                200: serializer_class(many=True),
                400: ErrorSerializer,
                403: ErrorSerializer,
                503: ErrorSerializer,
            },
        )
        def get(self, request, organization_id):
            query = strict_validate(s.AccountingQuerySerializer, request.query_params)
            return Response(
                services.read_accounting(request, organization_id, resource, **query)
            )

    return AccountingReadView
