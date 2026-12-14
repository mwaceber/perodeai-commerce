from drf_spectacular.utils import extend_schema
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from apps.accounts.serializers import ErrorSerializer
from apps.accounts.views import NoStoreAPIView
from apps.tenancy.management_serializers import (
    PaginationSerializer,
)

from . import serializers as schemas
from . import services


def validated(serializer_class, data):
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class ProductsView(NoStoreAPIView):
    parser_classes = [JSONParser]

    @extend_schema(
        operation_id="catalog_products_search",
        tags=["Catalogue"],
        parameters=[schemas.ProductSearchSerializer],
        responses={
            200: schemas.ProductReadSerializer(many=True),
            403: ErrorSerializer,
        },
    )
    def get(self, request, organization_id):
        filters = validated(
            schemas.ProductSearchSerializer,
            request.query_params,
        )

        return Response(
            services.search_products(
                request,
                organization_id,
                **filters,
            )
        )

    @extend_schema(
        operation_id="catalog_product_create",
        tags=["Catalogue"],
        request=schemas.ProductCreateSerializer,
        responses={
            201: schemas.CatalogResultSerializer,
            400: ErrorSerializer,
            403: ErrorSerializer,
            409: ErrorSerializer,
        },
    )
    def post(self, request, organization_id):
        payload = validated(
            schemas.ProductCreateSerializer,
            request.data,
        )

        return Response(
            services.write_catalog(
                request,
                organization_id,
                "product.create",
                payload,
            ),
            status=201,
        )


def mutation_view(
    *,
    action,
    serializer_class,
    method="post",
    response_status=201,
):
    """
    Construct a view for a fixed catalogue command.

    The route defines the operation and serializer.
    Customers cannot select arbitrary commands.
    """

    def handler(
        self,
        request,
        organization_id,
        resource_id=None,
    ):
        payload = validated(
            serializer_class,
            request.data,
        )

        result = services.write_catalog(
            request,
            organization_id,
            action,
            payload,
            resource_id,
        )

        return Response(
            result,
            status=response_status,
        )

    operation_id = "catalog_" + action.replace(".", "_")

    handler = extend_schema(
        operation_id=operation_id,
        tags=["Catalogue"],
        request=serializer_class,
        responses={
            response_status: schemas.CatalogResultSerializer,
            400: ErrorSerializer,
            403: ErrorSerializer,
            409: ErrorSerializer,
            503: ErrorSerializer,
        },
    )(handler)

    return type(
        operation_id,
        (NoStoreAPIView,),
        {
            "__module__": __name__,
            "parser_classes": [JSONParser],
            method: handler,
        },
    )


def resource_view(
    *,
    resource,
    operation_id=None,
    response_serializer=None,
):
    def get(
        self,
        request,
        organization_id,
        resource_id=None,
    ):
        pagination = validated(
            PaginationSerializer,
            request.query_params,
        )

        return Response(
            services.read_catalog(
                request,
                organization_id,
                resource,
                resource_id=resource_id,
                **pagination,
            )
        )

    name = operation_id or ("catalog_read_" + resource.replace("-", "_"))

    response_schema = (
        response_serializer(many=True)
        if response_serializer
        else {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": True,
            },
        }
    )

    get = extend_schema(
        operation_id=name,
        tags=["Catalogue"],
        parameters=[PaginationSerializer],
        responses={
            200: response_schema,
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
