from django.urls import path

from . import serializers as s
from .views import command_view, read_view

COMMANDS = [
    (
        "suppliers/configure/",
        "supplier.configure",
        s.SupplierProfileSerializer,
    ),
    (
        "quotes/create/",
        "quote.create",
        s.SupplierQuoteSerializer,
    ),
    (
        "orders/create/",
        "order.create",
        s.PurchaseOrderSerializer,
    ),
    (
        "orders/approve/",
        "order.approve",
        s.OrderActionSerializer,
    ),
    (
        "orders/place/",
        "order.place",
        s.OrderActionSerializer,
    ),
    (
        "orders/cancel/",
        "order.cancel",
        s.OrderActionSerializer,
    ),
    (
        "orders/close-short/",
        "order.close_short",
        s.OrderActionSerializer,
    ),
    (
        "receipts/create/",
        "receipt.create",
        s.GoodsReceiptSerializer,
    ),
    (
        "invoices/create/",
        "invoice.create",
        s.SupplierInvoiceSerializer,
    ),
    (
        "payments/record/",
        "payment.record",
        s.SupplierPaymentSerializer,
    ),
    (
        "returns/create/",
        "return.create",
        s.PurchaseReturnSerializer,
    ),
    (
        "credits/record/",
        "credit.record",
        s.SupplierCreditSerializer,
    ),
]


READS = [
    ("orders/", "orders"),
    ("orders/lines/", "lines"),
    ("orders/costs/", "order_costs"),
    ("receipts/", "receipts"),
    ("receipts/lines/", "receipt_lines"),
    ("receipts/costs/", "receipt_costs"),
    ("suppliers/", "supplier_profiles"),
    ("quotes/", "quotes"),
    ("returns/", "returns"),
    ("invoices/", "invoices"),
    ("payments/", "payments"),
    ("credits/", "credits"),
    ("suppliers/performance/", "supplier_performance"),
]


urlpatterns = [
    path(
        route,
        command_view(action, serializer).as_view(),
        name="procurement-" + action.replace(".", "-"),
    )
    for route, action, serializer in COMMANDS
]


urlpatterns += [
    path(
        route,
        read_view(resource).as_view(),
        name="procurement-read-" + resource,
    )
    for route, resource in READS
]
