from django.conf import settings
from django.urls import include, path
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularSwaggerView,
)
from rest_framework.permissions import AllowAny

from apps.portal.store import public_urls

api_v1_patterns = [
    path("stores/<slug:shop>/", include(public_urls)),
    path(
        "organizations/<uuid:organization_id>/retail/shop/",
        include("apps.portal.store"),
    ),
    path("organizations/<uuid:organization_id>/retail/", include("apps.portal.retail")),
    path(
        "organizations/<uuid:organization_id>/insights/", include("apps.insights.urls")
    ),
    path(
        "health/",
        include("apps.health.urls"),
    ),
    path(
        "auth/",
        include("apps.accounts.urls"),
    ),
    path(
        "organizations/",
        include("apps.tenancy.urls"),
    ),
    path(
        "organizations/",
        include("apps.tenancy.management_urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/catalog/",
        include("apps.catalog.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/inventory/",
        include("apps.inventory.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/sales/",
        include("apps.sales.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/procurement/",
        include("apps.procurement.urls"),
    ),
    path(
        "organizations/<uuid:organization_id>/accounting/",
        include("apps.accounting.urls"),
    ),
]

if settings.DEBUG:
    api_v1_patterns += [
        path(
            "schema/",
            SpectacularAPIView.as_view(
                api_version="v1",
                authentication_classes=[],
                permission_classes=[AllowAny],
            ),
            name="schema",
        ),
        path(
            "docs/",
            SpectacularSwaggerView.as_view(
                url_name="v1:schema",
                authentication_classes=[],
                permission_classes=[AllowAny],
            ),
            name="docs",
        ),
    ]


urlpatterns = [
    path("", include("apps.portal.urls")),
    path(
        "api/v1/",
        include(
            (api_v1_patterns, "api"),
            namespace="v1",
        ),
    ),
]


handler400 = "apps.core.exceptions.bad_request"
handler403 = "apps.core.exceptions.permission_denied"
handler404 = "apps.core.exceptions.not_found"
handler500 = "apps.core.exceptions.server_error"
