import os
from decimal import Decimal
from uuid import uuid4

import pytest

from tests.integration.test_business_management import (
    accept_invitation,
    create_actor,
    create_business,
    invite_existing,
    write,
)
from tests.integration.test_integrity import compete, database_connection
from tests.integration.test_inventory import command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("CI_INSIGHTS_TESTS") != "1",
        reason="Disposable CI database only",
    ),
]

PRODUCT = {"sku": "TEA", "name": "Tea", "price": "2500.01"}


def endpoint(org):
    return f"/api/v1/organizations/{org}/retail/"


def test_catalogue_replay_conflict_and_scope():
    owner, _, _ = create_actor()
    base = endpoint(create_business(owner))
    key = str(uuid4())
    assert write(owner, base + "products/", PRODUCT).status_code == 400
    mismatch = write(
        owner,
        base + "products/",
        PRODUCT,
        HTTP_IDEMPOTENCY_KEY=key,
        HTTP_RETAIL_ACTOR=str(uuid4()),
    )
    assert mismatch.status_code == 403

    def submit(client):
        return command(client, base, "products/", PRODUCT, key)

    assert sorted(compete(owner, [submit, submit])) == [200, 201]
    assert submit(owner).json()["sku"] == "TEA"
    assert (
        command(owner, base, "products/", PRODUCT | {"price": "25"}, key).status_code
        == 409
    )
    assert command(owner, base, "products/", PRODUCT).status_code == 409
    other, _, email = create_actor()
    assert submit(other).status_code == 403
    assert other.get(base + "options/").status_code == 403
    assert (
        command(
            owner, endpoint(create_business(owner)), "products/", PRODUCT, key
        ).status_code
        == 201
    )
    org = base.split("/")[4]
    _, token = invite_existing(owner, org, email, role="staff")
    assert accept_invitation(other, token).status_code == 201
    assert submit(other).status_code == 403
    with database_connection("perodeai_admin") as db:
        assert db.execute(
            "SELECT count(*) FROM commerce_catalog.products WHERE organization_id=%s",
            [org],
        ).fetchone() == (1,)
        assert not db.execute(
            """SELECT has_table_privilege('perodeai_app','platform.retail_commands','SELECT,INSERT,UPDATE,DELETE')"""
        ).fetchone()[0]


def test_resolving_a_missing_command_prevents_late_delivery():
    owner, _, _ = create_actor()
    base = endpoint(create_business(owner))
    key = str(uuid4())
    assert command(owner, base, "resolve/", {}, key).json()["committed"] is False
    assert command(owner, base, "products/", PRODUCT, key).status_code == 409
    assert command(owner, base, "resolve/", {}, key).json()["committed"] is False


def test_checkout_conservation_and_lost_responses():
    owner, _, _ = create_actor()
    org = create_business(owner)
    base = endpoint(org)
    root = f"/api/v1/organizations/{org}/"
    assert command(owner, root + "accounting/", "enable/", {}).status_code == 201
    branch = owner.get(base + "options/").json()["branches"][0]["id"]
    warehouse = command(
        owner,
        base,
        "warehouses/",
        {"branch_id": branch, "name": "Store", "code": "MAIN"},
    ).json()["warehouse_id"]
    customer = command(
        owner, root + "sales/", "customers/create/", {"display_name": "Buyer"}
    ).json()["customer_id"]
    lines = []
    for sku in ("TEA", "MILK"):
        item = command(owner, base, "products/", PRODUCT | {"sku": sku})
        assert item.status_code == 201, item.json()
        lot = item.json()["lot_id"]
        key = str(uuid4())
        data = {
            "warehouse_id": warehouse,
            "lot_id": lot,
            "quantity": "3",
            "unit_cost": "1500",
            "reason": "Stock",
        }
        assert command(owner, base, "receipts/", data, key).status_code == 201
        assert command(owner, base, "receipts/", data, key).status_code == 200
        assert (
            command(owner, base, "receipts/", data | {"quantity": "4"}, key).status_code
            == 409
        )
        assert command(owner, base, "resolve/", {}, key).json()["action"] == "receipt"
        lines.append({"lot_id": lot, "quantity": "2", "unit_price": "2500.01"})

    def stock():
        response = owner.get(base + "options/", {"warehouse_id": warehouse})
        return [Decimal(r["available"]) for r in response.json()["items"]]

    assert stock() == [3, 3]
    data = {
        "warehouse_id": warehouse,
        "customer_id": customer,
        "lines": lines,
        "method": "mobile_money",
        "external_reference": uuid4().hex,
        "payment_amount": "10000.04",
        "confirmed": True,
    }
    key = str(uuid4())
    for changes in (
        {"confirmed": False},
        {"external_reference": None},
        {"payment_amount": "9999"},
        {"lines": [lines[0] | {"unit_price": "2501"}, lines[1]]},
        {"lines": [lines[0] | {"quantity": "4"}], "payment_amount": "10000.04"},
    ):
        assert command(owner, base, "checkout/", data | changes, key).status_code in (
            400,
            409,
        )
    assert stock() == [3, 3]
    assert owner.get(root + "sales/transactions/").json() == []

    def pay(client):
        return command(client, base, "checkout/", data, key)

    assert sorted(compete(owner, [pay, pay])) == [200, 201]
    result = command(owner, base, "resolve/", {}, key).json()
    assert result["receipt_number"] == pay(owner).json()["receipt_number"]
    assert result["committed"] and Decimal(result["total"]) == Decimal("10000.04")
    assert stock() == [1, 1]
    assert (
        command(owner, base, "checkout/", data | {"method": "cash"}, key).status_code
        == 409
    )
    assert len(owner.get(root + "sales/transactions/").json()) == 1
    assert len(owner.get(root + "accounting/journals/").json()) == 4
    with database_connection("perodeai_admin") as db:
        assert db.execute(
            "SELECT count(*) FROM commerce_finance.reconciliation WHERE organization_id=%s",
            [org],
        ).fetchone() == (0,)
