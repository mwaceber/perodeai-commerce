from django.urls import path

from . import serializers as s
from .views import (
    ExpireDueView,
    inventory_command_view,
    inventory_read_view,
)

COMMANDS = [
    (
        "warehouses/create/",
        "warehouse.create",
        s.WarehouseCreateSerializer,
    ),
    (
        "warehouses/status/",
        "warehouse.status",
        s.WarehouseStatusSerializer,
    ),
    (
        "items/create/",
        "item.create",
        s.ItemCreateSerializer,
    ),
    (
        "lots/create/",
        "lot.create",
        s.LotCreateSerializer,
    ),
    (
        "receipts/",
        "receipt",
        s.ReceiptSerializer,
    ),
    (
        "issues/",
        "issue",
        s.IssueSerializer,
    ),
    (
        "transfers/",
        "transfer",
        s.TransferSerializer,
    ),
    (
        "adjustments/",
        "adjustment",
        s.AdjustmentSerializer,
    ),
    (
        "reservations/create/",
        "reserve",
        s.ReserveSerializer,
    ),
    (
        "reservations/release/",
        "release",
        s.ReservationResolutionSerializer,
    ),
    (
        "reservations/consume/",
        "consume",
        s.ReservationResolutionSerializer,
    ),
    (
        "reservations/expire/",
        "expire",
        s.ReservationResolutionSerializer,
    ),
    (
        "reorder/set/",
        "reorder.set",
        s.ReorderSerializer,
    ),
    (
        "reversals/create/",
        "correction.reverse",
        s.InventoryReversalSerializer,
    ),
]


READS = [
    ("warehouses/", "warehouses", None),
    ("items/", "items", None),
    ("lots/", "lots", None),
    ("balances/", "balances", s.BalanceSerializer),
    ("valuation/", "valuation", s.ValuationSerializer),
    ("movements/", "movements", s.MovementSerializer),
    ("reservations/", "reservations", None),
    ("reorder/", "reorder", None),
    ("reconciliation/", "reconciliation", None),
    ("audit/", "audit", None),
]


urlpatterns = [
    path(
        route,
        inventory_command_view(
            action,
            serializer,
        ).as_view(),
        name="inventory-" + action.replace(".", "-"),
    )
    for route, action, serializer in COMMANDS
]


urlpatterns += [
    path(
        route,
        inventory_read_view(
            resource,
            serializer,
        ).as_view(),
        name="inventory-read-" + resource,
    )
    for route, resource, serializer in READS
]

urlpatterns.append(
    path(
        "reservations/expire-due/",
        ExpireDueView.as_view(),
        name="inventory-expire-due",
    )
)
