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


def sales_command_view(action, serializer_class):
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
                {
                    "idempotency_key": ["A valid UUID header is required."],
                }
            ) from exc

        payload = strict_validate(
            serializer_class,
            request.data,
        )

        result = services.sales_command(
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

    operation_id = "sales_" + action.replace(".", "_")

    post = extend_schema(
        operation_id=operation_id,
        tags=["Sales"],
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
            200: schemas.SalesCommandResultSerializer,
            201: schemas.SalesCommandResultSerializer,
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


def sales_read_view(resource, serializer_class):
    def get(self, request, organization_id):
        filters = validated(
            schemas.SalesQuerySerializer,
            request.query_params,
        )

        return Response(
            services.read_sales(
                request,
                organization_id,
                resource,
                **filters,
            )
        )

    operation_id = "sales_read_" + resource

    get = extend_schema(
        operation_id=operation_id,
        tags=["Sales"],
        parameters=[schemas.SalesQuerySerializer],
        responses={
            200: serializer_class(many=True),
            400: ErrorSerializer,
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
