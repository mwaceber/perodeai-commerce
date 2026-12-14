from django.urls import path

from . import serializers as s
from .views import (
    ProductsView,
    mutation_view,
    resource_view,
)

urlpatterns = [
    path(
        "products/",
        ProductsView.as_view(),
        name="catalog-products",
    ),
]


CREATE_ROUTES = [
    (
        "categories/create/",
        "category.create",
        s.CategoryCreateSerializer,
    ),
    (
        "variants/create/",
        "variant.create",
        s.VariantCreateSerializer,
    ),
    (
        "identifiers/create/",
        "identifier.create",
        s.IdentifierSerializer,
    ),
    (
        "attributes/create/",
        "attribute.create",
        s.AttributeDefinitionSerializer,
    ),
    (
        "suppliers/create/",
        "supplier.create",
        s.SupplierCreateSerializer,
    ),
    (
        "variant-suppliers/link/",
        "supplier.link",
        s.SupplierLinkSerializer,
    ),
    (
        "media/create/",
        "media.create",
        s.MediaCreateSerializer,
    ),
]


UPDATE_ROUTES = [
    (
        "categories/<uuid:resource_id>/",
        "category.update",
        s.CategoryUpdateSerializer,
    ),
    (
        "products/<uuid:resource_id>/",
        "product.update",
        s.ProductUpdateSerializer,
    ),
    (
        "products/<uuid:resource_id>/status/",
        "product.status",
        s.LifecycleSerializer,
    ),
    (
        "variants/<uuid:resource_id>/",
        "variant.update",
        s.VariantUpdateSerializer,
    ),
    (
        "variants/<uuid:resource_id>/status/",
        "variant.status",
        s.LifecycleSerializer,
    ),
    (
        "products/<uuid:resource_id>/attributes/set/",
        "product.attribute.set",
        s.AttributeValueSerializer,
    ),
    (
        "variants/<uuid:resource_id>/attributes/set/",
        "variant.attribute.set",
        s.AttributeValueSerializer,
    ),
    (
        "suppliers/<uuid:resource_id>/",
        "supplier.update",
        s.SupplierUpdateSerializer,
    ),
]


for route, action, serializer in CREATE_ROUTES:
    urlpatterns.append(
        path(
            route,
            mutation_view(
                action=action,
                serializer_class=serializer,
            ).as_view(),
            name="catalog-" + action.replace(".", "-"),
        )
    )


for route, action, serializer in UPDATE_ROUTES:
    urlpatterns.append(
        path(
            route,
            mutation_view(
                action=action,
                serializer_class=serializer,
                method="put",
                response_status=200,
            ).as_view(),
            name="catalog-" + action.replace(".", "-"),
        )
    )


urlpatterns.append(
    path(
        "variants/<uuid:resource_id>/prices/create/",
        mutation_view(
            action="price.create",
            serializer_class=s.PriceCreateSerializer,
        ).as_view(),
        name="catalog-price-create",
    )
)


READ_ROUTES = [
    ("units/", "units", None),
    ("categories/", "categories", None),
    ("attributes/", "attributes", None),
    ("suppliers/", "suppliers", None),
    ("events/", "events", None),
    (
        "variants/",
        "variants",
        s.VariantReadSerializer,
    ),
    (
        "products/<uuid:resource_id>/variants/",
        "variants",
        s.VariantReadSerializer,
    ),
    (
        "products/<uuid:resource_id>/attributes/",
        "product-attributes",
        None,
    ),
    (
        "variants/<uuid:resource_id>/attributes/",
        "variant-attributes",
        None,
    ),
    (
        "variants/<uuid:resource_id>/identifiers/",
        "identifiers",
        None,
    ),
    (
        "variants/<uuid:resource_id>/prices/",
        "price-history",
        s.PriceReadSerializer,
    ),
    (
        "variants/<uuid:resource_id>/cost-history/",
        "price-history-cost",
        s.PrivatePriceReadSerializer,
    ),
    (
        "variants/<uuid:resource_id>/suppliers/",
        "variant-suppliers",
        None,
    ),
    (
        "products/<uuid:resource_id>/media/",
        "media",
        None,
    ),
]


for index, (route, resource, serializer) in enumerate(READ_ROUTES):
    operation_id = f"catalog_read_{resource.replace('-', '_')}_{index}"

    urlpatterns.append(
        path(
            route,
            resource_view(
                resource=resource,
                operation_id=operation_id,
                response_serializer=serializer,
            ).as_view(),
            name=operation_id.replace("_", "-"),
        )
    )
