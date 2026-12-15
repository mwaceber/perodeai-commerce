from uuid import UUID

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    extend_schema,
)
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from apps.accounts.serializers import ErrorSerializer
from apps.accounts.views import NoStoreAPIView
from apps.integrity.transactions import strict_validate

from . import serializers as schemas
from . import services


def validated(serializer_class, data):
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def inventory_command_view(action, serializer_class):
    def post(self, request, organization_id):
        try:
            key = UUID(
                request.headers.get(
                    "Idempotency-Key",
                    "",
                )
            )

        except (ValueError, TypeError) as exc:
            raise ValidationError(
                {"idempotency_key": ["A valid UUID header is required."]}
            ) from exc

        payload = strict_validate(
            serializer_class,
            request.data,
        )

        result = services.inventory_command(
            request,
            organization_id,
            key,
            action,
            payload,
        )

        return Response(
            result,
            status=200 if result["replayed"] else 201,
        )

    operation_id = "inventory_" + action.replace(".", "_")

    post = extend_schema(
        operation_id=operation_id,
        tags=["Inventory"],
        parameters=[
            OpenApiParameter(
                name="Idempotency-Key",
                type=OpenApiTypes.UUID,
                location=OpenApiParameter.HEADER,
                required=True,
            )
        ],
        request=serializer_class,
        responses={
            200: schemas.InventoryResultSerializer,
            201: schemas.InventoryResultSerializer,
            400: ErrorSerializer,
            403: ErrorSerializer,
            409: ErrorSerializer,
            503: ErrorSerializer,
        },
    )(post)

    return type(
        operation_id,
        (NoStoreAPIView,),
        {
            "__module__": __name__,
            "parser_classes": [JSONParser],
            "post": post,
        },
    )


def inventory_read_view(resource, serializer_class=None):
    def get(self, request, organization_id):
        filters = validated(
            schemas.InventoryQuerySerializer,
            request.query_params,
        )

        return Response(
            services.read_inventory(
                request,
                organization_id,
                resource,
                **filters,
            )
        )

    operation_id = "inventory_read_" + resource.replace("-", "_")

    response_schema = (
        serializer_class(many=True)
        if serializer_class
        else {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": True,
            },
        }
    )

    get = extend_schema(
        operation_id=operation_id,
        tags=["Inventory"],
        parameters=[schemas.InventoryQuerySerializer],
        responses={
            200: response_schema,
            403: ErrorSerializer,
            503: ErrorSerializer,
        },
    )(get)

    return type(
        operation_id,
        (NoStoreAPIView,),
        {
            "__module__": __name__,
            "get": get,
        },
    )


class ExpireDueView(NoStoreAPIView):
    parser_classes = [JSONParser]

    @extend_schema(
        operation_id="inventory_expire_due",
        tags=["Inventory"],
        request=schemas.ExpiryBatchSerializer,
        responses={
            200: schemas.ExpiryBatchResultSerializer,
            403: ErrorSerializer,
            503: ErrorSerializer,
        },
    )
    def post(self, request, organization_id):
        payload = validated(
            schemas.ExpiryBatchSerializer,
            request.data,
        )

        return Response(
            services.expire_due_reservations(
                request,
                organization_id,
                payload["limit"],
            )
        )
