from django.urls import path

from .views import (
    MyOrganizationsView,
    OrganizationDetailsView,
)

urlpatterns = [
    path(
        "",
        MyOrganizationsView.as_view(),
        name="organization-list",
    ),
    path(
        "<uuid:organization_id>/",
        OrganizationDetailsView.as_view(),
        name="organization-detail",
    ),
]
