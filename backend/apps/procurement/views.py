from uuid import UUID

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    extend_schema,
)
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from apps.accounts.serializers import ErrorSerializer
from apps.accounts.views import NoStoreAPIView
from apps.integrity.transactions import strict_validate

from . import serializers as s
from . import services


def command_view(action, serializer_class):
    def post(self, request, organization_id):
        try:
            key = UUID(request.headers.get("Idempotency-Key", ""))

        except (ValueError, TypeError) as exc:
            raise ValidationError(
                {"idempotency_key": ["A valid UUID header is required."]}
            ) from exc

        payload = strict_validate(
            serializer_class,
            request.data,
        )

        result = services.procurement_command(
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

    name = "procurement_" + action.replace(".", "_")

    post = extend_schema(
        operation_id=name,
        tags=["Procurement"],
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
            200: s.ProcurementResultSerializer,
            201: s.ProcurementResultSerializer,
            400: ErrorSerializer,
            403: ErrorSerializer,
            409: ErrorSerializer,
            503: ErrorSerializer,
        },
    )(post)

    return type(
        name,
        (NoStoreAPIView,),
        {
            "__module__": __name__,
            "parser_classes": [JSONParser],
            "post": post,
        },
    )


def read_view(resource):
    def get(self, request, organization_id):
        query = s.ProcurementQuerySerializer(
            data=request.query_params,
        )

        query.is_valid(raise_exception=True)

        result = services.read_procurement(
            request,
            organization_id,
            resource,
            **query.validated_data,
        )

        return Response(result)

    name = "procurement_read_" + resource

    get = extend_schema(
        operation_id=name,
        tags=["Procurement"],
        parameters=[s.ProcurementQuerySerializer],
        responses={
            200: serializers.ListSerializer(child=serializers.DictField()),
            400: ErrorSerializer,
            403: ErrorSerializer,
            503: ErrorSerializer,
        },
    )(get)

    return type(
        name,
        (NoStoreAPIView,),
        {
            "__module__": __name__,
            "get": get,
        },
    )
