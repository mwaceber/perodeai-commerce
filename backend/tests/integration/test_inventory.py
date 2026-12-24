import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

import psycopg
import pytest
from django.conf import settings
from django.db import connections

from tests.integration.test_business_management import (
    accept_invitation,
    create_actor,
    create_business,
    invite_existing,
    new_client,
    write,
)
from tests.integration.test_catalog import (
    catalog_url,
    change_status,
    create_price,
    create_product,
    create_variant,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("CI_INVENTORY_TESTS") != "1",
        reason="Requires disposable CI database.",
    ),
]


def inventory_url(org):
    return f"/api/v1/organizations/{org}/inventory/"


def command(client, base, route, payload, key=None):
    return write(
        client,
        base + route,
        payload,
        HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
    )


def create_warehouse(
    owner,
    org,
    branch_id=None,
    code="MAIN",
):
    if branch_id is None:
        branches = owner.get(f"/api/v1/organizations/{org}/branches/").json()

        branch_id = branches[0]["id"]

    response = command(
        owner,
        inventory_url(org),
        "warehouses/create/",
        {
            "branch_id": branch_id,
            "code": code,
            "name": code + " Warehouse",
        },
    )

    assert response.status_code == 201, response.json()

    return response.json()["warehouse_id"]


def setup_inventory(tracking_mode="none"):
    owner, owner_id, _ = create_actor()

    org = create_business(owner)

    catalog = catalog_url(org)
    inventory = inventory_url(org)

    product = create_product(owner, catalog)

    variant = create_variant(
        owner,
        catalog,
        product,
    )

    assert (
        create_price(
            owner,
            catalog,
            variant,
        ).status_code
        == 201
    )

    assert (
        change_status(
            owner,
            catalog,
            "variants",
            variant,
            "active",
            1,
        ).status_code
        == 200
    )

    assert (
        change_status(
            owner,
            catalog,
            "products",
            product,
            "active",
            1,
        ).status_code
        == 200
    )

    warehouse = create_warehouse(owner, org)

    item = command(
        owner,
        inventory,
        "items/create/",
        {
            "variant_id": variant,
            "tracking_mode": tracking_mode,
        },
    )

    assert item.status_code == 201, item.json()

    return {
        "owner": owner,
        "owner_id": owner_id,
        "org": org,
        "base": inventory,
        "product": product,
        "variant": variant,
        "warehouse": warehouse,
        "item": item.json()["item_id"],
        "lot": item.json()["default_lot_id"],
    }


def receipt(fixture, quantity, cost, key=None):
    return command(
        fixture["owner"],
        fixture["base"],
        "receipts/",
        {
            "warehouse_id": fixture["warehouse"],
            "lot_id": fixture["lot"],
            "quantity": str(quantity),
            "unit_cost": str(cost),
            "reason": "Test receipt",
        },
        key=key,
    )


def balance(fixture, private=False):
    resource = "valuation/" if private else "balances/"

    response = fixture["owner"].get(
        fixture["base"] + resource,
        {"warehouse_id": fixture["warehouse"]},
    )

    assert response.status_code == 200

    return response.json()[0]


def assert_reconciled(fixture):
    response = fixture["owner"].get(fixture["base"] + "reconciliation/")

    assert response.status_code == 200

    records = response.json()

    assert records

    assert all(row["is_consistent"] for row in records)


def test_weighted_average_and_reconciliation():
    f = setup_inventory()

    assert receipt(f, 30, 12000).status_code == 201
    assert receipt(f, 20, 14000).status_code == 201

    current = balance(f, private=True)

    assert Decimal(current["on_hand"]) == 50

    assert Decimal(current["inventory_value"]) == Decimal("640000")

    assert Decimal(current["average_unit_cost"]) == Decimal("12800")

    issued = command(
        f["owner"],
        f["base"],
        "issues/",
        {
            "warehouse_id": f["warehouse"],
            "lot_id": f["lot"],
            "quantity": "12",
            "reason": "Authorized test withdrawal",
        },
    )

    assert issued.status_code == 201

    current = balance(f, private=True)

    assert Decimal(current["on_hand"]) == 38

    assert Decimal(current["inventory_value"]) == Decimal("486400")

    assert_reconciled(f)


def test_negative_stock_and_fractional_count_rejected():
    f = setup_inventory()

    assert receipt(f, 10, 1000).status_code == 201

    result = command(
        f["owner"],
        f["base"],
        "issues/",
        {
            "warehouse_id": f["warehouse"],
            "lot_id": f["lot"],
            "quantity": "11",
            "reason": "Excess stock test",
        },
    )

    assert result.status_code == 409

    assert receipt(f, "1.5", 1000).status_code == 400

    assert Decimal(balance(f)["on_hand"]) == 10

    assert_reconciled(f)


def test_receipt_idempotency():
    f = setup_inventory()

    key = str(uuid4())

    first = receipt(f, 10, 1000, key)

    assert first.status_code == 201

    replay = receipt(f, 10, 1000, key)

    assert replay.status_code == 200

    assert replay.json()["replayed"] is True

    assert replay.json()["operation_id"] == first.json()["operation_id"]

    assert receipt(f, 20, 1000, key).status_code == 409

    assert Decimal(balance(f)["on_hand"]) == 10

    movements = f["owner"].get(f["base"] + "movements/").json()

    assert len(movements) == 1

    assert_reconciled(f)


def test_atomic_stock_transfer():
    f = setup_inventory()

    assert receipt(f, 30, 12000).status_code == 201

    second = create_warehouse(
        f["owner"],
        f["org"],
        code="SECOND",
    )

    transfer = command(
        f["owner"],
        f["base"],
        "transfers/",
        {
            "warehouse_id": f["warehouse"],
            "destination_warehouse_id": second,
            "lot_id": f["lot"],
            "quantity": "10",
            "reason": "Warehouse transfer",
        },
    )

    assert transfer.status_code == 201

    source = balance(f, private=True)

    destination = (
        f["owner"]
        .get(
            f["base"] + "valuation/",
            {"warehouse_id": second},
        )
        .json()[0]
    )

    assert Decimal(source["on_hand"]) == 20
    assert Decimal(destination["on_hand"]) == 10

    assert Decimal(source["inventory_value"]) + Decimal(
        destination["inventory_value"]
    ) == Decimal("360000")

    movements = f["owner"].get(f["base"] + "movements/").json()

    transfer_movements = [
        row
        for row in movements
        if row["operation_id"] == transfer.json()["operation_id"]
    ]

    assert len(transfer_movements) == 2

    assert sum(Decimal(row["quantity_delta"]) for row in transfer_movements) == 0

    assert_reconciled(f)


def test_failed_transfer_has_no_partial_movement():
    f = setup_inventory()

    assert receipt(f, 10, 1000).status_code == 201

    destination = create_warehouse(
        f["owner"],
        f["org"],
        code="DESTINATION",
    )

    response = command(
        f["owner"],
        f["base"],
        "transfers/",
        {
            "warehouse_id": f["warehouse"],
            "destination_warehouse_id": destination,
            "lot_id": f["lot"],
            "quantity": "11",
            "reason": "Invalid transfer test",
        },
    )

    assert response.status_code == 409

    assert Decimal(balance(f)["on_hand"]) == 10

    assert (
        f["owner"]
        .get(
            f["base"] + "balances/",
            {"warehouse_id": destination},
        )
        .json()
        == []
    )

    assert_reconciled(f)


def test_reservation_lifecycle():
    f = setup_inventory()

    assert receipt(f, 20, 1000).status_code == 201

    payload = {
        "warehouse_id": f["warehouse"],
        "lot_id": f["lot"],
        "quantity": "8",
        "expires_in_minutes": 15,
    }

    reservation = command(
        f["owner"],
        f["base"],
        "reservations/create/",
        payload,
    )

    assert reservation.status_code == 201

    reservation_id = reservation.json()["reservation_id"]

    current = balance(f)

    assert Decimal(current["on_hand"]) == 20
    assert Decimal(current["reserved"]) == 8
    assert Decimal(current["available"]) == 12

    denied = command(
        f["owner"],
        f["base"],
        "issues/",
        {
            "warehouse_id": f["warehouse"],
            "lot_id": f["lot"],
            "quantity": "13",
            "reason": "Reserved stock protection",
        },
    )

    assert denied.status_code == 409

    consumed = command(
        f["owner"],
        f["base"],
        "reservations/consume/",
        {"reservation_id": reservation_id},
    )

    assert consumed.status_code == 201

    current = balance(f, private=True)

    assert Decimal(current["on_hand"]) == 12
    assert Decimal(current["reserved"]) == 0

    assert Decimal(current["inventory_value"]) == Decimal("12000")

    assert (
        command(
            f["owner"],
            f["base"],
            "reservations/consume/",
            {"reservation_id": reservation_id},
        ).status_code
        == 409
    )

    second = command(
        f["owner"],
        f["base"],
        "reservations/create/",
        {
            **payload,
            "quantity": "5",
        },
    )

    assert second.status_code == 201

    released = command(
        f["owner"],
        f["base"],
        "reservations/release/",
        {
            "reservation_id": second.json()["reservation_id"],
        },
    )

    assert released.status_code == 201

    assert Decimal(balance(f)["available"]) == 12

    assert_reconciled(f)


def test_concurrent_reservations_prevent_overselling():
    f = setup_inventory()

    assert receipt(f, 10, 1000).status_code == 201

    session_key = f["owner"].cookies[settings.SESSION_COOKIE_NAME].value

    clients = [new_client(), new_client()]

    for client in clients:
        client.cookies[settings.SESSION_COOKIE_NAME] = session_key

    def attempt(client):
        try:
            response = command(
                client,
                f["base"],
                "reservations/create/",
                {
                    "warehouse_id": f["warehouse"],
                    "lot_id": f["lot"],
                    "quantity": "7",
                    "expires_in_minutes": 15,
                },
            )

            return response.status_code

        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attempt, clients))

    assert sorted(results) == [201, 409]

    current = balance(f)

    assert Decimal(current["on_hand"]) == 10
    assert Decimal(current["reserved"]) == 7
    assert Decimal(current["available"]) == 3

    assert_reconciled(f)


def test_concurrent_receipt_replay():
    f = setup_inventory()

    session_key = f["owner"].cookies[settings.SESSION_COOKIE_NAME].value

    clients = [new_client(), new_client()]

    for client in clients:
        client.cookies[settings.SESSION_COOKIE_NAME] = session_key

    key = str(uuid4())

    def attempt(client):
        try:
            response = command(
                client,
                f["base"],
                "receipts/",
                {
                    "warehouse_id": f["warehouse"],
                    "lot_id": f["lot"],
                    "quantity": "10",
                    "unit_cost": "1000",
                    "reason": "Concurrent receipt",
                },
                key=key,
            )

            return (
                response.status_code,
                response.json()["operation_id"],
            )

        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attempt, clients))

    assert sorted(status for status, _ in results) == [200, 201]

    assert len({operation_id for _, operation_id in results}) == 1

    assert Decimal(balance(f)["on_hand"]) == 10

    assert_reconciled(f)


def test_branch_scope_and_valuation_permissions():
    f = setup_inventory()

    manager, _, manager_email = create_actor()

    assert receipt(f, 10, 12000).status_code == 201

    branches_url = f"/api/v1/organizations/{f['org']}/branches/"

    main_branch = f["owner"].get(branches_url).json()[0]["id"]

    created_branch = write(
        f["owner"],
        branches_url,
        {
            "code": "OTHER",
            "name": "Other Branch",
        },
    )

    assert created_branch.status_code == 201

    other_warehouse = create_warehouse(
        f["owner"],
        f["org"],
        branch_id=created_branch.json()["id"],
        code="OTHER",
    )

    _, token = invite_existing(
        f["owner"],
        f["org"],
        manager_email,
        role="manager",
        scope="assigned",
        branch_ids=[main_branch],
    )

    assert (
        accept_invitation(
            manager,
            token,
        ).status_code
        == 201
    )

    visible = manager.get(f["base"] + "warehouses/").json()

    assert [row["id"] for row in visible] == [f["warehouse"]]

    assert manager.get(f["base"] + "valuation/").status_code == 403

    assert (
        manager.get(
            f["base"] + "balances/",
            {"warehouse_id": other_warehouse},
        ).status_code
        == 403
    )

    rows = manager.get(f["base"] + "balances/").json()

    assert "inventory_value" not in rows[0]

    forbidden = command(
        manager,
        f["base"],
        "transfers/",
        {
            "warehouse_id": f["warehouse"],
            "destination_warehouse_id": other_warehouse,
            "lot_id": f["lot"],
            "quantity": "2",
            "reason": "Unauthorized destination",
        },
    )

    assert forbidden.status_code == 403

    assert Decimal(balance(f)["on_hand"]) == 10


def test_cross_tenant_inventory_access():
    f = setup_inventory()

    outsider, _, _ = create_actor()

    other_org = create_business(outsider)

    other_base = inventory_url(other_org)

    assert outsider.get(f["base"] + "balances/").status_code == 403

    assert outsider.get(other_base + "balances/").json() == []

    forbidden = command(
        outsider,
        other_base,
        "receipts/",
        {
            "warehouse_id": f["warehouse"],
            "lot_id": f["lot"],
            "quantity": "10",
            "unit_cost": "1000",
            "reason": "Cross-tenant test",
        },
    )

    assert forbidden.status_code == 403


def test_expired_lot_is_not_sellable():
    f = setup_inventory(tracking_mode="expiry")

    lot = command(
        f["owner"],
        f["base"],
        "lots/create/",
        {
            "item_id": f["item"],
            "lot_code": "EXPIRED-BATCH",
            "expires_on": "2000-01-01",
        },
    )

    assert lot.status_code == 201

    f["lot"] = lot.json()["lot_id"]

    assert receipt(f, 10, 1000).status_code == 201

    current = balance(f)

    assert Decimal(current["on_hand"]) == 10
    assert Decimal(current["available"]) == 10

    assert Decimal(current["sellable_available"]) == 0

    reserve = command(
        f["owner"],
        f["base"],
        "reservations/create/",
        {
            "warehouse_id": f["warehouse"],
            "lot_id": f["lot"],
            "quantity": "1",
        },
    )

    assert reserve.status_code == 400

    disposal = command(
        f["owner"],
        f["base"],
        "adjustments/",
        {
            "warehouse_id": f["warehouse"],
            "lot_id": f["lot"],
            "direction": "decrease",
            "quantity": "10",
            "reason": "Expired merchandise disposal",
        },
    )

    assert disposal.status_code == 201

    current = balance(f, private=True)

    assert Decimal(current["on_hand"]) == 0
    assert Decimal(current["inventory_value"]) == 0

    assert_reconciled(f)


@pytest.mark.parametrize("resource", ["products", "variants"])
def test_positive_adjustment_cannot_restock_archived_merchandise(resource):
    f = setup_inventory()
    owner = f["owner"]
    catalog = catalog_url(f["org"])
    assert (
        change_status(
            owner, catalog, "products", f["product"], "inactive", 2
        ).status_code
        == 200
    )
    if resource == "variants":
        assert (
            change_status(
                owner, catalog, resource, f["variant"], "inactive", 2
            ).status_code
            == 200
        )
    assert (
        change_status(
            owner, catalog, resource, f[resource[:-1]], "archived", 3
        ).status_code
        == 200
    )
    response = command(
        owner,
        f["base"],
        "adjustments/",
        {
            "warehouse_id": f["warehouse"],
            "lot_id": f["lot"],
            "direction": "increase",
            "quantity": "1",
            "unit_cost": "1000",
            "reason": "Stock count",
        },
    )
    assert response.status_code == 400
    assert receipt(f, 1, 1000).status_code == 400
    assert owner.get(f["base"] + "valuation/").json() == []


def test_reorder_and_warehouse_lifecycle():
    f = setup_inventory()

    assert receipt(f, 10, 1000).status_code == 201

    rule = command(
        f["owner"],
        f["base"],
        "reorder/set/",
        {
            "warehouse_id": f["warehouse"],
            "item_id": f["item"],
            "minimum_quantity": "5",
            "reorder_point": "15",
            "target_quantity": "50",
        },
    )

    assert rule.status_code == 201

    recommendation = f["owner"].get(f["base"] + "reorder/").json()[0]

    assert recommendation["reorder_required"] is True

    assert Decimal(recommendation["suggested_quantity"]) == 40

    deactivate = command(
        f["owner"],
        f["base"],
        "warehouses/status/",
        {
            "warehouse_id": f["warehouse"],
            "is_active": False,
        },
    )

    assert deactivate.status_code == 409

    catalog = catalog_url(f["org"])

    assert (
        change_status(
            f["owner"],
            catalog,
            "products",
            f["product"],
            "inactive",
            2,
        ).status_code
        == 200
    )

    assert (
        change_status(
            f["owner"],
            catalog,
            "products",
            f["product"],
            "archived",
            3,
        ).status_code
        == 409
    )

    assert_reconciled(f)


def test_expired_reservation_is_released(monkeypatch):
    f = setup_inventory()

    assert receipt(f, 10, 1000).status_code == 201

    reservation = command(
        f["owner"],
        f["base"],
        "reservations/create/",
        {
            "warehouse_id": f["warehouse"],
            "lot_id": f["lot"],
            "quantity": "6",
            "expires_in_minutes": 15,
        },
    )

    assert reservation.status_code == 201

    reservation_id = reservation.json()["reservation_id"]

    database = settings.DATABASES["default"]

    # Disposable CI administrator access is used
    # solely to establish a past expiration timestamp.

    with psycopg.connect(
        dbname=database["NAME"],
        host=database["HOST"],
        port=database["PORT"],
        user="perodeai_admin",
        password=os.environ["CI_ADMIN_PASSWORD"],
        connect_timeout=5,
    ) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                UPDATE commerce_inventory.reservations

                SET
                    created_at =
                        NOW() - INTERVAL '30 minutes',

                    expires_at =
                        NOW() - INTERVAL '15 minutes'

                WHERE organization_id = %s::UUID
                  AND id = %s::UUID
                """,
                [f["org"], reservation_id],
            )

            assert cursor.rowcount == 1

    denied = command(
        f["owner"],
        f["base"],
        "reservations/consume/",
        {"reservation_id": reservation_id},
    )

    assert denied.status_code == 409

    result = write(
        f["owner"],
        f["base"] + "reservations/expire-due/",
        {"limit": 50},
    )

    assert result.status_code == 200
    assert result.json()["expired_count"] == 1

    current = balance(f)

    assert Decimal(current["on_hand"]) == 10
    assert Decimal(current["reserved"]) == 0
    assert Decimal(current["available"]) == 10

    assert_reconciled(f)


def test_final_withdrawal_removes_rounding_residual():
    f = setup_inventory()

    assert receipt(f, 1, 100).status_code == 201
    assert receipt(f, 2, 0).status_code == 201

    for _ in range(3):
        result = command(
            f["owner"],
            f["base"],
            "issues/",
            {
                "warehouse_id": f["warehouse"],
                "lot_id": f["lot"],
                "quantity": "1",
                "reason": "Valuation rounding test",
            },
        )

        assert result.status_code == 201

    current = balance(f, private=True)

    assert Decimal(current["on_hand"]) == 0

    assert Decimal(current["inventory_value"]) == 0

    assert current["average_unit_cost"] is None

    assert_reconciled(f)
