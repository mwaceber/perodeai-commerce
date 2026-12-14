from django.urls import path

from . import serializers as s
from .views import (
    sales_command_view,
    sales_read_view,
)

COMMANDS = [
    (
        "customers/create/",
        "customer.create",
        s.CustomerCreateSerializer,
    ),
    (
        "drafts/create/",
        "draft.create",
        s.DraftCreateSerializer,
    ),
    (
        "confirm/",
        "confirm",
        s.SaleActionSerializer,
    ),
    (
        "complete/",
        "complete",
        s.CompleteSaleSerializer,
    ),
    (
        "cancel/",
        "cancel",
        s.SaleActionSerializer,
    ),
    (
        "payments/record/",
        "payment.record",
        s.RecordPaymentSerializer,
    ),
    (
        "returns/record/",
        "return.record",
        s.ReturnSerializer,
    ),
    (
        "refunds/record/",
        "refund.record",
        s.RefundSerializer,
    ),
]


READS = [
    ("transactions/", "sales", s.SaleReadSerializer),
    ("profit/", "profit", s.ProfitReadSerializer),
    ("lines/", "lines", s.SaleLineReadSerializer),
    ("payments/", "payments", s.PaymentReadSerializer),
    ("returns/", "returns", s.ReturnReadSerializer),
    ("customers/", "customers", s.CustomerReadSerializer),
    ("events/", "events", s.SaleEventSerializer),
    (
        "reconciliation/",
        "reconciliation",
        s.ReconciliationSerializer,
    ),
]


urlpatterns = [
    path(
        route,
        sales_command_view(
            action,
            serializer,
        ).as_view(),
        name="sales-" + action.replace(".", "-"),
    )
    for route, action, serializer in COMMANDS
]


urlpatterns += [
    path(
        route,
        sales_read_view(
            resource,
            serializer,
        ).as_view(),
        name="sales-read-" + resource,
    )
    for route, resource, serializer in READS
]
