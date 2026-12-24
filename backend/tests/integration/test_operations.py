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
    (transfer,) = read(f, "movements", search="EAST")
    assert transfer["type"] == "transfer" and transfer["reason"] == loc["reason"]
    assert transfer["actor"] == str(f["owner_id"])
    legs = transfer["legs"]
    assert [Decimal(leg["quantity"]) for leg in legs] == [-2, 2]
    assert [leg["type"] for leg in legs] == ["transfer_out", "transfer_in"]
    for leg in legs:
        assert read(f, "movements", search=leg["id"]) == [transfer]
    assert (
        read(
            {"owner": f["owner"], "org": team.create_business(f["owner"])},
            "movements",
            search=transfer["id"],
        )
        == []
    )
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


def test_partial_checkout_is_atomic_recoverable_and_requires_named_customer():
    f = sales.prepare()
    customer = submit(
        f, "customer_create", {"display_name": "Counter buyer", "enrolled": False}
    )["customer_id"]
    payload = {
        "warehouse_id": f["warehouse"],
        "customer_id": customer,
        "total": "50000",
        "lines": [{"lot_id": f["lot"], "unit_price": "25000", "quantity": "2"}],
        "payments": [{"method": "cash", "amount": "25000"}],
    }
    action = "partial_checkout"
    for invalid in (
        {"confirmed": False},
        {"customer_id": None},
        {"payments": []},
        {"payments": [{"method": "cash", "amount": "50000"}]},
        {"payments": [{"method": "cash", "amount": "50001"}]},
        {"payments": [{"method": "mobile_money", "amount": "100"}]},
    ):
        assert post(f, action, payload | invalid).status_code == 400
    assert post(f, action, payload | {"total": "60000"}).status_code == 409
    assert Decimal(inventory.balance(f)["on_hand"]) == 10
    assert not sales.read(f, "transactions")
    result = submit(f, action, payload)
    assert Decimal(result["outstanding"]) == 25000
    assert Decimal(inventory.balance(f)["on_hand"]) == 8
    (invoice,) = read(f, "receivables")
    assert Decimal(invoice["paid"]) == Decimal(invoice["due"]) == 25000
    assert len(sales.read(f, "payments", result["sale_id"])) == 1
    sales.assert_sales_reconciled(f, result["sale_id"])


@pytest.mark.parametrize("role", ["staff", "manager"])
def test_branch_counter_payment_modes_recovery_and_reassignment(role):
    f = sales.prepare()
    owner, org = f["owner"], f["org"]
    branches = f"/api/v1/organizations/{org}/branches/"
    branch = owner.get(branches).json()[0]["id"]
    other = team.write(
        owner, branches, {"code": "WEST", "name": "Other branch"}
    ).json()["id"]
    forbidden = inventory.create_warehouse(owner, org, branch_id=other, code="WEST")
    client, _, email = team.create_actor()
    _, token = team.invite_existing(
        owner, org, email, role=role, scope="assigned", branch_ids=[branch]
    )
    assert team.accept_invitation(client, token).status_code == 201
    counter = endpoint(org) + "counter/"

    def send(path, data, key=None):
        return inventory.command(client, counter, path + "/", data, key)

    assert client.get(endpoint(org) + "options/").status_code == 403
    assert (
        team.write(
            client, endpoint(org) + "register/", {"resource": "movements"}
        ).status_code
        == 403
    )
    assert (
        client.get(counter + "options/", {"warehouse_id": forbidden}).status_code == 403
    )
    opts = client.get(counter + "options/", {"warehouse_id": f["warehouse"]}).json()
    assert [w["id"] for w in opts["warehouses"]] == [str(f["warehouse"])]
    assert len(opts["items"]) == 1 and "branches" not in opts
    assert "cost" not in str(opts)
    customer = submit(
        f,
        "customer_create",
        {
            "display_name": "Retail buyer",
            "external_reference": "AB-10",
            "enrolled": False,
        },
    )["customer_id"]
    for term in ("", "AB", "%"):
        assert (
            team.write(
                client, counter + "lookup/", {"resource": "customers", "search": term}
            ).json()["items"]
            == []
        )
    assert team.write(
        client, counter + "lookup/", {"resource": "customers", "search": "AB-10"}
    ).json()["items"] == [
        {"id": customer, "display_name": "Retail buyer", "external_reference": "AB-10"}
    ]
    assert (
        team.write(
            client, counter + "lookup/", {"resource": "orders", "search": ""}
        ).status_code
        == 400
    )
    base = {
        "warehouse_id": f["warehouse"],
        "confirmed": True,
        "total": "50000",
        "lines": [{"lot_id": f["lot"], "unit_price": "25000", "quantity": "2"}],
    }
    full = base | {
        "payments": [
            {"method": "cash", "amount": "20000"},
            {"method": "cash", "amount": "30000"},
        ]
    }
    assert send("checkout", full | {"warehouse_id": forbidden}).status_code == 403
    assert send("checkout", full | {"total": "51000"}).status_code == 400
    assert (
        send(
            "checkout",
            full
            | {"lines": [{"lot_id": f["lot"], "unit_price": "50000", "quantity": "1"}]},
        ).status_code
        == 409
    )
    assert send("operations/customer_invoice", base).status_code == 400
    sealed = str(uuid4())
    assert send("resolve", {}, sealed).json()["committed"] is False
    assert send("checkout", full, sealed).status_code == 409
    key = str(uuid4())
    posted = send("checkout", full, key)
    assert posted.status_code == 201, posted.json()
    replay = send("resolve", {}, key)
    assert (
        replay.json()
        == send("checkout", full, key).json()
        == posted.json() | {"replayed": True}
    )
    sale = posted.json()["sale_id"]
    assert len(sales.read(f, "payments", sale)) == 2
    named = base | {"customer_id": customer}
    assert send("operations/customer_invoice", named).status_code == 201
    partial = send(
        "operations/partial_checkout",
        named | {"payments": [{"method": "cash", "amount": "25000"}]},
    )
    assert partial.status_code == 201, partial.json()
    assert Decimal(partial.json()["outstanding"]) == 25000
    assert Decimal(inventory.balance(f)["on_hand"]) == 4
    receipts = counter + "receipts/"
    assert len(client.get(receipts).json()["items"]) == 3
    (item,) = client.get(receipts, {"sale_id": sale}).json()["items"]
    assert item["number"] == posted.json()["receipt_number"]
    assert Decimal(item["received"]) == 50000 and Decimal(item["due"]) == 0
    assert not any(
        field in str(item) for field in ("cost", "cogs", "customer", "reference")
    )
    (line,) = item["lines"]
    assert line["movement"] and Decimal(line["delta"]) == -2
    assert owner.get(receipts, {"sale_id": sale}).status_code == 403
    (review,) = read(f, "catalogue")
    edit = {
        "name": "Updated fragrance",
        "variant": "Updated 50 ml",
        "variant_id": review["id"],
        "product_version": review["product_version"],
        "variant_version": review["variant_version"],
        "expected_revision": review["revision"],
        "selling_price": "26000.0000",
        "acquisition_cost": "12500.0000",
        "reason": "Next trading day",
    }
    assert (
        team.write(
            client, endpoint(org) + "register/", {"resource": "catalogue"}
        ).status_code
        == 403
    )
    assert post(f, "catalogue_edit", edit, client=client).status_code == 403
    assert post(f, "catalogue_edit", edit | {"confirmed": False}).status_code == 400
    assert post(f, "catalogue_edit", edit | {"selling_price": "0"}).status_code == 400
    assert (
        post(f, "catalogue_edit", edit | {"variant_id": str(uuid4())}).status_code
        == 409
    )
    assert post(f, "catalogue_edit", edit | {"expected_revision": 1}).status_code == 409
    assert read(f, "catalogue") == [review]
    result = submit(f, "catalogue_edit", edit)
    assert result["revision"] == 3 and "cost" not in str(result)
    assert post(f, "catalogue_edit", edit).status_code == 409
    (updated,) = read(f, "catalogue", search="Updated fragrance")
    assert updated["variant"] == edit["variant"]
    assert Decimal(updated["selling_price"]) == 26000
    assert Decimal(updated["acquisition_cost"]) == 12500
    assert updated["sku"] == review["sku"]
    assert "acquisition_cost" not in read(f, "variants")[0]
    assert send("checkout", full).status_code == 409
    assert send("checkout", full, key).json() == replay.json()
    assert client.get(receipts, {"sale_id": sale}).json()["items"] == [item]
    assert Decimal(line["price"]) == 25000
    row = next(r for r in read(f, "members") if r["email"] == email)
    submit(
        f,
        "member_edit",
        {
            "principal_id": row["principal_id"],
            "updated_at": row["updated_at"],
            "role_code": role,
            "status": "active",
            "branch_scope": "assigned",
            "branch_ids": [other],
        },
    )
    assert client.get(receipts).json()["items"] == []
    assert client.get(receipts, {"sale_id": sale}).status_code == 403
    assert send("resolve", {}, key).status_code == 403
    assert send("checkout", full, key).status_code == 403
    assert send("checkout", full).status_code == 403
    assert Decimal(inventory.balance(f)["on_hand"]) == 4


def test_counter_cannot_recover_a_former_administrators_request():
    f = sales.prepare()
    client, _, email = team.create_actor()
    _, token = team.invite_existing(f["owner"], f["org"], email, role="admin")
    assert team.accept_invitation(client, token).status_code == 201
    key = str(uuid4())
    assert (
        post(
            f,
            "customer_create",
            {"display_name": "Synthetic", "enrolled": False},
            key,
            client,
        ).status_code
        == 201
    )
    row = next(r for r in read(f, "members") if r["email"] == email)
    submit(
        f,
        "member_edit",
        {
            "principal_id": row["principal_id"],
            "updated_at": row["updated_at"],
            "role_code": "staff",
            "status": "active",
            "branch_scope": "all",
            "branch_ids": [],
        },
    )
    for route in ["counter/resolve/", "resolve/"]:
        assert (
            inventory.command(client, endpoint(f["org"]), route, {}, key).status_code
            == 403
        )


def test_branch_manager_transfer_and_count_review():
    f = sales.prepare()
    org, owner, warehouse = f["org"], f["owner"], f["warehouse"]
    branches = f"/api/v1/organizations/{org}/branches/"
    first = owner.get(branches).json()[0]["id"]
    second, third = [
        team.write(owner, branches, {"code": code, "name": code}).json()["id"]
        for code in ("EAST", "WEST")
    ]
    east = inventory.create_warehouse(owner, org, second, "EAST")
    west = inventory.create_warehouse(owner, org, third, "WEST")

    def member(role):
        client, _, email = team.create_actor()
        _, token = team.invite_existing(
            owner, org, email, role=role, scope="assigned", branch_ids=[first, second]
        )
        assert team.accept_invitation(client, token).status_code == 201
        return client, email

    manager, email = member("manager")
    staff, _ = member("staff")
    mf = f | {"owner": manager}
    base = endpoint(org)

    def act(action, data, key=None, client=manager):
        return inventory.command(
            client,
            base + "counter/",
            "operations/" + action + "/",
            {"confirmed": True, **data},
            key,
        )

    def snapshot(source):
        (row,) = read(mf, "branch_stock", target=source)
        assert "cost" not in str(row) and "value" not in str(row)
        return {
            "warehouse_id": source,
            "lot_id": row["id"],
            "expected_on_hand": row["on_hand"],
            "balance_version": row["balance_version"],
            "reason": "Monthly audit",
        }

    for user, resource, target in [
        (staff, "branch_stock", warehouse),
        (manager, "branch_stock", west),
        (manager, "proposals", None),
        (staff, "branch_history", None),
    ]:
        assert (
            team.write(
                user,
                base + "register/",
                {"resource": resource, **({"target": target} if target else {})},
            ).status_code
            == 403
        )
    first_snapshot = snapshot(warehouse)
    count = first_snapshot | {"counted": "9"}
    transfer = first_snapshot | {"destination_warehouse_id": east, "quantity": "2"}
    assert (
        act(
            "branch_transfer", transfer | {"destination_warehouse_id": west}
        ).status_code
        == 403
    )
    assert act("branch_transfer", transfer | {"warehouse_id": west}).status_code == 403
    assert act("branch_transfer", transfer, client=staff).status_code == 403
    assert act("propose_count", count, client=staff).status_code == 403
    assert act("propose_count", count | {"unit_cost": "1"}).status_code == 400
    assert (
        post(
            f,
            "stocktake",
            {k: v for k, v in count.items() if k != "balance_version"},
            client=manager,
        ).status_code
        == 403
    )
    submitted = act("propose_count", count)
    assert submitted.status_code == 201, submitted.json()
    review = {
        "proposal_id": submitted.json()["proposal_id"],
        "decision": "approve",
        "reason": "Verified",
    }
    assert Decimal(inventory.balance(f)["on_hand"]) == 10
    assert post(f, "review_count", review, client=manager).status_code == 403
    key = str(uuid4())
    moved = act("branch_transfer", transfer, key)
    assert moved.status_code == 201, moved.json()
    assert act("branch_transfer", transfer, key).json() == moved.json() | {
        "replayed": True
    }
    assert inventory.command(
        manager, base + "counter/", "resolve/", {}, key
    ).json() == moved.json() | {"replayed": True}
    assert act("branch_transfer", transfer).status_code == 409
    assert act("propose_count", count).status_code == 409
    (history,) = read(mf, "branch_history", search=moved.json()["operation_id"])
    assert [Decimal(leg["quantity"]) for leg in history["legs"]] == [-2, 2]
    assert history["destination"] == "EAST Warehouse"
    assert (
        act(
            "branch_transfer",
            snapshot(east) | {"destination_warehouse_id": warehouse, "quantity": "2"},
        ).status_code
        == 201
    )
    assert Decimal(inventory.balance(f)["on_hand"]) == 10
    assert read(f, "proposals")[0]["stale"]
    assert post(f, "review_count", review).status_code == 409
    submit(
        f,
        "review_count",
        review | {"decision": "reject", "reason": "Recount after transfer"},
    )
    assert post(f, "review_count", review).status_code == 409

    new = snapshot(warehouse) | {"counted": "9"}
    proposed = act("propose_count", new)
    assert proposed.status_code == 201
    review["proposal_id"] = proposed.json()["proposal_id"]
    assert post(f, "review_count", review | {"unit_cost": "50"}).status_code == 400
    assert sorted(
        compete(
            owner, [lambda client: post(f, "review_count", review, client=client)] * 2
        )
    ) == [201, 409]
    assert Decimal(inventory.balance(f)["on_hand"]) == 9
    (audit,) = read(mf, "branch_history", search=review["proposal_id"])
    assert audit["decision"] == "approve" and audit["review_reason"] == "Verified"
    assert (
        audit["reviewer"] == str(f["owner_id"])
        and audit["actor_id"] != audit["reviewer"]
    )
    assert Decimal(audit["legs"][0]["quantity"]) == -1
    assert audit["reason"] == "Monthly audit"
    gain = act("propose_count", snapshot(warehouse) | {"counted": "10"})
    review["proposal_id"] = gain.json()["proposal_id"]
    assert post(f, "review_count", review).status_code == 400
    submit(f, "review_count", review | {"unit_cost": "12000"})
    assert Decimal(inventory.balance(f)["on_hand"]) == 10
    row = next(r for r in read(f, "members") if r["email"] == email)
    submit(
        f,
        "member_edit",
        {
            "principal_id": row["principal_id"],
            "updated_at": row["updated_at"],
            "role_code": "manager",
            "status": "active",
            "branch_scope": "assigned",
            "branch_ids": [first],
        },
    )
    assert (
        inventory.command(manager, base + "counter/", "resolve/", {}, key).status_code
        == 403
    )
    assert act("branch_transfer", transfer, key).status_code == 403
    assert all(not r["destination"] for r in read(mf, "branch_history"))
    assert_integrity(f)

    # Promotion must not let a submitter sign off on their own earlier count.
    pending = act("propose_count", snapshot(warehouse) | {"counted": "9"})
    assert pending.status_code == 201
    review["proposal_id"] = pending.json()["proposal_id"]
    other = {"owner": owner, "org": team.create_business(owner)}
    assert read(other, "proposals") == []
    assert post(other, "review_count", review).status_code == 403
    row = next(r for r in read(f, "members") if r["email"] == email)
    submit(
        f,
        "member_edit",
        {
            "principal_id": row["principal_id"],
            "updated_at": row["updated_at"],
            "role_code": "admin",
            "status": "active",
            "branch_scope": "all",
            "branch_ids": [],
        },
    )
    assert read(mf, "proposals")[0]["id"] == review["proposal_id"]
    assert post(f, "review_count", review, client=manager).status_code == 403
    assert Decimal(inventory.balance(f)["on_hand"]) == 10
    submit(f, "review_count", review | {"decision": "reject"})


def test_manager_catalogue_request_owner_review_and_atomic_activation():
    owner, _, _ = team.create_actor()
    org = team.create_business(owner)
    base = endpoint(org)
    f = {"owner": owner, "org": org}
    branches = f"/api/v1/organizations/{org}/branches/"
    first = owner.get(branches).json()[0]["id"]
    second = team.write(owner, branches, {"code": "NORTH", "name": "North"}).json()[
        "id"
    ]
    manager, _, email = team.create_actor()
    _, token = team.invite_existing(
        owner, org, email, role="manager", scope="assigned", branch_ids=[first]
    )
    assert team.accept_invitation(manager, token).status_code == 201
    mf = f | {"owner": manager}
    assert [b["id"] for b in read(mf, "catalogue_branches")] == [first]
    payload = {
        "branch_id": first,
        "name": "Amber perfume",
        "sku": "AMBER-50",
        "variant": "50 ml",
        "unit_code": "EA",
        "price": "20000",
        "acquisition_cost": "12000.1250",
        "supplier_code": "OILS",
        "supplier_name": "Synthetic Oils",
        "payment_term_days": 14,
        "expected_lead_days": 3,
        "warehouse_code": "SOUTH",
        "warehouse_name": "South shop",
    }

    def propose(changes=None, key=None, client=manager):
        return inventory.command(
            client,
            base + "counter/",
            "operations/propose_product/",
            {"confirmed": True, **payload, **(changes or {})},
            key,
        )

    def decision(result):
        return {
            "catalogue_request_id": result["catalogue_request_id"],
            "decision": "approve",
            "reason": "Reviewed terms",
        }

    assert propose({"branch_id": second}).status_code == 403
    assert propose({"supplier_name": None}).status_code == 400
    assert propose({"confirmed": False}).status_code == 400
    assert propose({"acquisition_cost": "-1"}).status_code == 400
    assert propose(client=owner).status_code == 403
    key = str(uuid4())
    created = propose(key=key)
    assert created.status_code == 201, created.json()
    result = created.json()
    assert "cost" not in str(result)
    assert propose(key=key).json() == result | {"replayed": True}
    assert propose({"price": "22000"}, key).status_code == 409
    assert inventory.command(
        manager, base + "counter/", "resolve/", {}, key
    ).json() == result | {"replayed": True}
    assert "acquisition_cost" not in read(mf, "my_products")[0]
    assert (
        team.write(
            manager, base + "register/", {"resource": "product_requests"}
        ).status_code
        == 403
    )
    assert read(f, "catalogue") == read(f, "suppliers") == []
    (record,) = read(f, "product_requests", search="AMBER")
    assert record["acquisition_cost"] == "12000.1250" and record["eligible"]
    review = decision(result)
    assert post(f, "review_product", review, client=manager).status_code == 403
    other = {"owner": owner, "org": team.create_business(owner)}
    assert read(other, "product_requests") == []
    assert post(other, "review_product", review).status_code == 403
    approved = submit(f, "review_product", review)
    assert post(f, "review_product", review).status_code == 409
    (product,) = read(f, "catalogue")
    assert product["sku"] == "AMBER-50" and product["unit_code"] == "EA"
    assert product["variant"] == "50 ml" and product["revision"] == "1"
    assert (
        product["acquisition_cost"] == "12000.1250"
        and Decimal(product["selling_price"]) == 20000
    )
    (supplier,) = read(f, "suppliers")
    assert supplier["payment_term_days"] == 14 and supplier["expected_lead_days"] == 3
    (link,) = owner.get(
        sales.catalog_url(org) + f"variants/{product['id']}/suppliers/"
    ).json()
    assert link["is_preferred"] and link["supplier_id"] == approved["supplier_id"]
    (lot,) = read(mf, "branch_stock", target=approved["warehouse_id"])
    assert lot["id"] == approved["lot_id"] and Decimal(lot["on_hand"]) == 0
    assert read(mf, "my_products")[0]["decision"] == "approve"
    assert (
        inventory.command(
            owner,
            endpoint(other["org"]),
            "products/",
            {"sku": "AMBER-50", "name": "Other", "price": "500"},
        ).status_code
        == 201
    )

    duplicate = propose({"warehouse_code": "CANCEL", "supplier_code": "CANCEL"})
    failed = decision(duplicate.json())
    assert post(f, "review_product", failed).status_code == 409
    assert (
        len(read(f, "suppliers"))
        == len(owner.get(base + "options/").json()["warehouses"])
        == 1
    )
    submit(
        f, "review_product", failed | {"decision": "reject", "reason": "Duplicate SKU"}
    )
    reuse = {
        "sku": "AMBER-100",
        "variant": "100 ml",
        "supplier_name": None,
        "warehouse_name": None,
        "payment_term_days": None,
        "expected_lead_days": None,
    }
    next_review = decision(propose(reuse).json())
    assert sorted(
        compete(
            owner,
            [lambda client: post(f, "review_product", next_review, client=client)] * 2,
        )
    ) == [201, 409]
    assert len(read(f, "catalogue")) == 2 and len(read(f, "suppliers")) == 1

    new_key = str(uuid4())
    pending = decision(propose(reuse | {"sku": "AMBER-30"}, new_key).json())
    row = next(r for r in read(f, "members") if r["email"] == email)
    submit(
        f,
        "member_edit",
        {
            "principal_id": row["principal_id"],
            "updated_at": row["updated_at"],
            "role_code": "manager",
            "status": "active",
            "branch_scope": "assigned",
            "branch_ids": [second],
        },
    )
    assert (
        inventory.command(
            manager, base + "counter/", "resolve/", {}, new_key
        ).status_code
        == 403
    )
    assert read(mf, "my_products") == []
    assert not read(f, "product_requests")[0]["eligible"]
    assert post(f, "review_product", pending).status_code == 409
    submit(
        f,
        "review_product",
        pending | {"decision": "reject", "reason": "Branch changed"},
    )
    assert len(read(f, "catalogue")) == 2
