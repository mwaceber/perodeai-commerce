import os
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.core import mail
from django.test import override_settings

from tests.integration import test_business_management as team
from tests.integration import test_inventory as inventory
from tests.integration import test_sales as sales
from tests.integration.test_integrity import assert_integrity, compete
from tests.integration.test_retail import endpoint

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("CI_INSIGHTS_TESTS") != "1",
        reason="Disposable CI only",
    ),
]


def read(f, resource, **query):
    response = team.write(
        f["owner"], endpoint(f["org"]) + "register/", {"resource": resource, **query}
    )
    assert response.status_code == 200, response.json()
    return response.json()["items"]


def post(f, action, body, key=None, client=None):
    return inventory.command(
        client or f["owner"],
        endpoint(f["org"]),
        "operations/" + action + "/",
        {"confirmed": True, **body},
        key,
    )


def submit(f, action, body):
    key = str(uuid4())
    response = post(f, action, body, key)
    assert response.status_code == 201, response.json()
    result = response.json()
    assert result["action"] == action
    replay = post(f, action, body, key)
    assert replay.status_code == 200 and replay.json() == result | {"replayed": True}
    resolved = inventory.command(f["owner"], endpoint(f["org"]), "resolve/", {}, key)
    assert resolved.json() == replay.json()
    return result


def test_purchasing_to_return_and_stocktake():
    f = inventory.setup_inventory()
    supplier = {
        "code": "BEANS",
        "name": "Beans Co",
        "payment_term_days": 10,
        "expected_lead_days": 2,
        "purchasing_enabled": True,
    }
    supplier_id = submit(f, "supplier_create", supplier)["supplier_id"]
    (row,) = read(f, "suppliers")
    assert row["id"] == supplier_id
    edit = {
        "supplier_id": supplier_id,
        "name": "Coffee Co",
        "is_active": True,
        "updated_at": row["updated_at"],
        "terms_updated": row["terms_updated"],
        "payment_term_days": 30,
        "expected_lead_days": 4,
        "purchasing_enabled": True,
    }
    submit(f, "supplier_edit", edit)
    assert post(f, "supplier_edit", edit).status_code == 409
    assert read(f, "variants")[0]["id"] == str(f["variant"])
    draft = {
        "supplier_id": supplier_id,
        "warehouse_id": f["warehouse"],
        "expected_delivery_date": (date.today() + timedelta(days=7)).isoformat(),
        "lines": [{"variant_id": f["variant"], "quantity": "6", "unit_cost": "1000"}],
    }
    order = submit(f, "order_create", draft)["purchase_order_id"]
    assert Decimal(read(f, "orders")[0]["amount"]) == 6000
    assert len(read(f, "order_lines", target=order)) == 1
    ids = {"purchase_order_id": order}
    assert post(f, "order_place", ids).status_code == 409
    submit(f, "order_approve", ids)
    submit(f, "order_place", ids)
    base = endpoint(f["org"])
    line = team.write(
        f["owner"], base + "lookup/", {"resource": "lines", **ids}
    ).json()["items"][0]
    payload = {
        **ids,
        "delivery_reference": "DC-8",
        "lines": [
            {"purchase_order_line_id": line["id"], "quantity": "6", "lot_id": f["lot"]}
        ],
    }
    assert (
        inventory.command(f["owner"], base, "supplier-receipts/", payload).status_code
        == 201
    )
    (delivered,) = read(f, "deliveries")
    returned = {
        **ids,
        "receipt_line_id": delivered["id"],
        "expected_remaining": "6",
        "quantity": "2",
        "reason": "Damage",
    }
    submit(f, "purchase_return", returned)
    assert post(f, "purchase_return", returned).status_code == 409

    def stock():
        return Decimal(read(f, "stock", target=f["warehouse"])[0]["on_hand"])

    assert stock() == 4
    loc = {
        "warehouse_id": f["warehouse"],
        "lot_id": f["lot"],
        "reason": "Verified count",
    }
    submit(f, "stocktake", loc | {"expected_on_hand": "4", "counted": "4"})
    count = loc | {"expected_on_hand": "4", "counted": "5", "unit_cost": "1000"}
    assert sorted(
        compete(
            f["owner"], [lambda client: post(f, "stocktake", count, client=client)] * 2
        )
    ) == [201, 409]
    assert stock() == 5
    submit(f, "stocktake", loc | {"expected_on_hand": "5", "counted": "4"})
    submit(
        f,
        "adjustment",
        loc | {"expected_on_hand": "4", "direction": "decrease", "quantity": "1"},
    )
    warehouse = inventory.create_warehouse(f["owner"], f["org"], code="EAST")
    submit(
        f,
        "transfer",
        loc
        | {
            "expected_on_hand": "3",
            "destination_warehouse_id": warehouse,
            "quantity": "2",
        },
    )
    assert stock() == 1
    assert sorted(Decimal(row["variance"]) for row in read(f, "counts")) == [-1, 0, 1]
    cancel_id = submit(f, "order_create", draft)["purchase_order_id"]
    cancel = {
        "purchase_order_id": cancel_id,
        "expected_status": "draft",
        "expected_received": "0",
    }
    assert (
        post(f, "order_cancel", cancel | {"expected_status": "ordered"}).status_code
        == 409
    )
    assert submit(f, "order_cancel", cancel)["status"] == "cancelled"
    assert_integrity(f)


def test_invoice_receivable_loyalty_returns_and_reports():
    f = sales.prepare()
    owner = f["owner"]
    assert (
        inventory.command(
            owner, f"/api/v1/organizations/{f['org']}/accounting/", "enable/", {}
        ).status_code
        == 201
    )
    details = {"display_name": "Jane", "external_reference": "J-8", "enrolled": True}
    customer = submit(f, "customer_create", details)["customer_id"]
    edit = details | {"customer_id": customer, "revision": 1, "enrolled": False}
    submit(f, "customer_edit", edit)
    assert post(f, "customer_edit", edit).status_code == 409
    invoice = {
        "warehouse_id": f["warehouse"],
        "customer_id": customer,
        "total": "50000",
        "lines": [{"lot_id": f["lot"], "unit_price": "25000", "quantity": "2"}],
    }
    assert post(f, "customer_invoice", invoice | {"total": "123"}).status_code == 409
    sale = submit(f, "customer_invoice", invoice)["sale_id"]
    (customer_row,) = read(f, "customers")
    assert (
        not customer_row["enrolled"]
        and customer_row["purchases"] == 1
        and Decimal(customer_row["due"]) == 50000
    )
    assert read(f, "receivables")[0]["id"] == sale
    assert Decimal(read(f, "receivables")[0]["total_due"]) == 50000
    snapshot = {"sale_id": sale, "credit": "0", "refunded": "0", "paid": "0"}
    payment = submit(
        f, "customer_payment", snapshot | {"method": "cash", "amount": "40000"}
    )["payment_id"]
    assert (
        post(
            f, "customer_payment", snapshot | {"method": "cash", "amount": "1"}
        ).status_code
        == 409
    )
    line = sales.read(f, "lines", sale)[0]
    submit(
        f,
        "customer_return",
        snapshot
        | {
            "paid": "40000",
            "sale_line_id": line["id"],
            "quantity": "1",
            "restock": True,
            "reason": "Unwanted",
        },
    )
    assert Decimal(read(f, "refunds")[0]["refund"]) == 15000
    submit(
        f,
        "customer_refund",
        snapshot
        | {
            "paid": "40000",
            "credit": "25000",
            "amount": "15000",
            "original_payment_id": payment,
            "reason": "Returned",
        },
    )
    assert not read(f, "receivables") and not read(f, "refunds")
    rows = read(f, "statements", from_day="2020-01-01", through_day="2099-01-01")
    amounts = {row["code"]: Decimal(row["balance"]) for row in rows}
    assert (
        sum(amounts.values()) == 0 and amounts["AR"] == 0 and amounts["SALES"] == -25000
    )
    assert_integrity(f)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
def test_management_preserves_actor_scope_and_sends_one_invitation():
    owner, _, _ = team.create_actor()
    f = {"owner": owner, "org": team.create_business(owner)}
    branch = submit(f, "branch_create", {"name": "West", "code": "WEST"})["branch_id"]
    rows = owner.get(f"/api/v1/organizations/{f['org']}/branches/").json()
    stamp = next(row["updated_at"] for row in rows if row["id"] == branch)
    submit(
        f,
        "branch_edit",
        {
            "branch_id": branch,
            "updated_at": stamp,
            "name": "West shop",
            "status": "active",
        },
    )
    member, _, email = team.create_actor()
    scope = {"role_code": "staff", "branch_scope": "assigned", "branch_ids": [branch]}
    before = len(getattr(mail, "outbox", []))
    result = submit(f, "invite", scope | {"email": email})
    assert len(mail.outbox) == before + 1 and "activation_required" not in result
    assert (
        team.accept_invitation(member, team.extract_token(mail.outbox[-1])).status_code
        == 201
    )
    assert read(f, "permissions")
    row = next(r for r in read(f, "members") if r["email"] == email)
    edit = scope | {
        "principal_id": row["principal_id"],
        "updated_at": row["updated_at"],
        "role_code": "manager",
        "status": "active",
    }
    assert post(f, "member_edit", edit, client=member).status_code == 403
    submit(f, "member_edit", edit)
    assert post(f, "member_edit", edit).status_code == 409
    assert (
        team.write(
            member, endpoint(f["org"]) + "register/", {"resource": "customers"}
        ).status_code
        == 403
    )
    assert (
        post(
            f, "branch_create", {"name": "Denied", "code": "NO"}, client=member
        ).status_code
        == 403
    )
    other = {"owner": owner, "org": team.create_business(owner)}
    assert post(other, "member_edit", edit).status_code in (403, 409)
    assert post(
        other, "invite", scope | {"email": "other@example.invalid"}
    ).status_code in (400, 403)


def test_commercial_commands_share_recovery_seals_and_tenant_isolation():
    f = inventory.setup_inventory()
    other = {"owner": f["owner"], "org": team.create_business(f["owner"])}
    row = {"display_name": "Buyer", "enrolled": True}
    key = str(uuid4())
    base = endpoint(f["org"])

    def add(client):
        return post(f, "customer_create", row, key, client)

    assert sorted(compete(f["owner"], [add, add])) == [200, 201]
    assert post(f, "customer_create", row | {"enrolled": False}, key).status_code == 409
    assert post(f, "customer_create", row | {"confirmed": False}).status_code == 400
    assert read(other, "customers") == []
    assert (
        team.write(
            f["owner"],
            endpoint(other["org"]) + "register/",
            {"resource": "stock", "target": f["warehouse"]},
        ).status_code
        == 403
    )
    seal = str(uuid4())
    assert (
        inventory.command(f["owner"], base, "resolve/", {}, seal).json()["committed"]
        is False
    )
    assert post(f, "customer_create", row, seal).status_code == 409
    assert len(read(f, "customers")) == 1
