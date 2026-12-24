import os
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from tests.integration import test_inventory as inventory
from tests.integration import test_procurement as procurement
from tests.integration import test_sales as sales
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
    lookup = {"resource": "sku", "search": "tea"}
    (item,) = write(owner, base + "register/", lookup).json()["items"]
    assert item["id"] == submit(owner).json()["variant_id"]
    assert item["status"] == item["product_status"] == "active"
    assert (
        write(owner, base + "register/", lookup | {"search": "TE"}).json()["items"]
        == []
    )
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
    assert write(other, base + "register/", lookup).status_code == 403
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


def test_order_receiving_is_scoped_partial_and_recoverable():
    f = procurement.prepare()
    owner, base = f["owner"], endpoint(f["org"])
    order = procurement.placed_order(f, 5)
    procurement.create_order(f)
    other = endpoint(create_business(owner))

    def lookup(resource, **params):
        return write(owner, base + "lookup/", {"resource": resource, **params}).json()[
            "items"
        ]

    assert [r["id"] for r in lookup("orders", search="development supplier")] == [order]
    assert lookup("orders", search="%") == []
    detail = {"resource": "lines", "purchase_order_id": order}
    assert write(owner, other + "lookup/", detail).json()["items"] == []
    stranger, _, _ = create_actor()
    assert write(stranger, base + "lookup/", detail).status_code == 403
    (line,) = lookup(**detail)
    assert Decimal(line["remaining"]) == 5
    assert line["lots"][0]["id"] == str(f["lot"])
    payload = procurement.receipt_payload(
        f,
        order,
        2,
        expenses=[
            {
                "expense_type": "freight",
                "amount": "500",
                "charged_by_supplier": False,
                "description": "Local delivery",
            }
        ],
    )
    key = str(uuid4())

    def receive(client):
        return command(client, base, "supplier-receipts/", payload, key)

    assert receive(stranger).status_code == 403
    assert command(owner, other, "supplier-receipts/", payload).status_code == 403
    assert sorted(compete(owner, [receive, receive])) == [200, 201]
    result = command(owner, base, "resolve/", {}, key).json()
    assert result["receipt_id"] == receive(owner).json()["receipt_id"]
    assert result["purchase_order_id"] == order
    assert (
        command(
            owner,
            base,
            "supplier-receipts/",
            payload | {"delivery_reference": "other"},
            key,
        ).status_code
        == 409
    )
    assert command(owner, base, "supplier-receipts/", payload).status_code == 409
    assert (
        command(
            owner, base, "supplier-receipts/", procurement.receipt_payload(f, order, 4)
        ).status_code
        == 409
    )
    assert Decimal(lookup(**detail)[0]["remaining"]) == 3
    assert (
        command(
            owner, base, "supplier-receipts/", procurement.receipt_payload(f, order, 3)
        ).status_code
        == 201
    )
    assert lookup("orders") == lookup(**detail) == []
    procurement.assert_integrity(f)


def test_customer_search_pages_are_literal_and_tenant_scoped():
    owner, actor, _ = create_actor()
    org = create_business(owner)
    base = endpoint(org)
    with database_connection("perodeai_admin") as db:
        db.execute(
            """INSERT INTO commerce_crm.customers(organization_id,display_name,created_by)
            SELECT %s,'Buyer ' || n,%s FROM generate_series(1,103) n""",
            [org, actor],
        )
    ref = "Duka_100%"
    customer = command(
        owner,
        sales.sales_url(org),
        "customers/create/",
        {"display_name": "Zawadi", "external_reference": ref},
    ).json()["customer_id"]

    def search(term="", offset=0):
        return write(
            owner,
            base + "lookup/",
            {"resource": "customers", "search": term, "offset": offset},
        ).json()

    assert search()["has_more"]
    assert len(search(offset=100)["items"]) == 4
    assert search("dUkA_100%") == search("zawa") == search("%")
    assert [r["id"] for r in search("zawa")["items"]] == [customer]
    assert (
        write(
            owner,
            endpoint(create_business(owner)) + "lookup/",
            {"resource": "customers", "search": ref},
        ).json()["items"]
        == []
    )


def test_split_payment_is_one_atomic_confirmed_sale():
    f = sales.prepare()
    owner, base = f["owner"], endpoint(f["org"])
    finance = f"/api/v1/organizations/{f['org']}/accounting/"
    assert command(owner, finance, "enable/", {}).status_code == 201
    key = str(uuid4())
    cash = {"method": "cash", "amount": "5000.01"}
    mobile = {
        "method": "mobile_money",
        "amount": "19999.99",
        "external_reference": uuid4().hex,
    }
    data = {
        "warehouse_id": f["warehouse"],
        "confirmed": True,
        "lines": [{"lot_id": f["lot"], "unit_price": "25000", "quantity": "1"}],
        "payments": [cash, mobile],
    }

    def pay(client, changes=None, k=key):
        return command(client, base, "checkout/", data | (changes or {}), k)

    for changes in (
        {"confirmed": False},
        {"method": "card"},
        {"payments": []},
        {"payments": [cash] * 21},
        {"payments": [mobile, mobile]},
        {"payments": [cash, mobile | {"external_reference": None}]},
    ):
        assert pay(owner, changes).status_code == 400
    for amount in ("5000", "5000.02"):
        assert (
            pay(owner, {"payments": [cash | {"amount": amount}, mobile]}).status_code
            == 409
        )
    assert sorted(compete(owner, [pay, pay])) == [200, 201]
    result = command(owner, base, "resolve/", {}, key).json()
    assert result["sale_id"] == pay(owner).json()["sale_id"]
    assert result["payment_count"] == 2
    assert pay(owner, {"payments": [mobile, cash]}).status_code == 409
    # A different key hits the existing reference after the first payment.
    journals = owner.get(finance + "journals/").json()
    assert isinstance(journals, list) and len(journals) >= 3
    assert pay(owner, k=str(uuid4())).status_code == 409
    assert owner.get(finance + "journals/").json() == journals
    payments = sales.read(f, "payments", result["sale_id"])
    assert sorted(Decimal(p["amount"]) for p in payments) == [
        Decimal("5000.01"),
        Decimal("19999.99"),
    ]
    assert len(sales.read(f, "transactions")) == 1
    sales.assert_sales_reconciled(f, result["sale_id"])
    stock = owner.get(base + "options/", {"warehouse_id": f["warehouse"]}).json()[
        "items"
    ]
    assert Decimal(stock[0]["available"]) == 9


def test_payable_invoice_and_partial_payment_recover_once():
    f = procurement.prepare()
    owner, base = f["owner"], endpoint(f["org"])
    finance = f"/api/v1/organizations/{f['org']}/accounting/"
    assert command(owner, finance, "enable/", {}).status_code == 201
    order = procurement.placed_order(f, 2)
    receipt = procurement.receive(
        f,
        order,
        2,
        reference="Delivery 87",
        expenses=[
            {
                "expense_type": "freight",
                "description": "Carrier",
                "amount": "500",
                "charged_by_supplier": False,
            },
            {
                "expense_type": "handling",
                "description": "Packing",
                "amount": "250.50",
                "charged_by_supplier": True,
            },
        ],
    ).json()["receipt_id"]

    def review(**filters):
        response = write(owner, base + "payables/", filters)
        assert response.status_code == 200, response.json()
        return response.json()

    assert review(search="Delivery 87", bucket="unbilled")["count"] == 1
    detail = review(receipt_id=receipt)
    assert Decimal(detail["unbilled"]) == Decimal("24250.50")
    assert Decimal(detail["items"][0]["independent_expenses"]) == 500
    assert len(detail["expenses"]) == 2 and len(detail["lines"]) == 1
    other = endpoint(create_business(owner))
    assert write(owner, other + "payables/", {}).json()["items"] == []
    assert write(owner, other + "payables/", {"receipt_id": receipt}).status_code == 403
    staff, _, email = create_actor()
    _, token = invite_existing(owner, f["org"], email, role="staff")
    assert accept_invitation(staff, token).status_code == 201
    assert write(staff, base + "payables/", {}).status_code == 403
    invoice = {
        "purchase_order_id": order,
        "receipt_id": receipt,
        "invoice_reference": "Bill 87",
        "invoice_date": (date.today() - timedelta(days=35)).isoformat(),
        "amount": "24250.50",
        "confirmed": True,
    }
    key = str(uuid4())

    def post(client):
        return command(client, base, "supplier-invoices/", invoice, key)

    assert post(staff).status_code == 403
    assert command(owner, other, "supplier-invoices/", invoice).status_code == 403
    assert (
        command(
            owner, base, "supplier-invoices/", invoice | {"confirmed": False}
        ).status_code
        == 400
    )
    assert (
        command(
            owner, base, "supplier-invoices/", invoice | {"amount": "24750.50"}
        ).status_code
        == 409
    )
    assert sorted(compete(owner, [post, post])) == [200, 201]
    result = command(owner, base, "resolve/", {}, key).json()
    assert result["invoice_id"] == post(owner).json()["invoice_id"]
    assert command(owner, base, "supplier-invoices/", invoice).status_code == 409
    assert command(owner, base, "products/", PRODUCT, key).status_code == 409
    assert review(bucket="unbilled")["count"] == 0
    assert review(bucket="overdue", search="bill 87")["count"] == 1
    payment = {
        "purchase_order_id": order,
        "invoice_id": result["invoice_id"],
        "method": "mobile_money",
        "amount": "4250.50",
        "external_reference": "M-87",
        "confirmed": True,
        "expected_paid": "0",
        "expected_credited": "0",
    }
    k = str(uuid4())

    def pay(client):
        return command(client, base, "supplier-payments/", payment, k)

    assert (
        command(
            owner, base, "supplier-payments/", payment | {"external_reference": None}
        ).status_code
        == 400
    )
    assert (
        command(
            owner, base, "supplier-payments/", payment | {"amount": "24250.51"}
        ).status_code
        == 409
    )
    assert sorted(compete(owner, [pay, pay])) == [200, 201]
    assert (
        command(owner, base, "resolve/", {}, k).json()["payment_id"]
        == pay(owner).json()["payment_id"]
    )
    next_payment = payment | {
        "method": "cash",
        "amount": "100",
        "external_reference": None,
    }
    # The amount still fits, but the balance reviewed before the first payment is stale.
    assert command(owner, base, "supplier-payments/", next_payment).status_code == 409
    assert (
        command(owner, base, "supplier-payments/", next_payment, k).status_code == 409
    )
    assert (
        command(
            owner, base, "supplier-payments/", payment | {"expected_paid": "4250.50"}
        ).status_code
        == 409
    )
    partial = review(receipt_id=receipt)
    assert len(partial["entries"]) == 1
    assert Decimal(partial["outstanding"]) == 20000
    assert partial["items"][0]["status"] == "partially_paid"
    final = next_payment | {"expected_paid": "4250.50", "amount": "20000"}
    seal = str(uuid4())
    assert not command(owner, base, "resolve/", {}, seal).json()["committed"]
    assert command(owner, base, "supplier-payments/", final, seal).status_code == 409
    assert command(owner, base, "supplier-payments/", final).status_code == 201
    assert review(bucket="settled")["count"] == 1
    assert review(bucket="open")["items"] == []
    assert Decimal(pay(owner).json()["outstanding"]) == 20000
    assert len(review(receipt_id=receipt)["entries"]) == 2
    procurement.assert_integrity(f)
    with database_connection("perodeai_admin") as db:
        assert db.execute(
            "SELECT count(*) FROM commerce_finance.reconciliation WHERE organization_id=%s",
            [f["org"]],
        ).fetchone() == (0,)


def test_recoverable_after_payment_requires_documented_return_credit():
    f = procurement.prepare()
    owner, base = f["owner"], endpoint(f["org"])
    order = procurement.placed_order(f, 2)
    receipt = procurement.receive(f, order, 2).json()["receipt_id"]
    invoice = procurement.invoice(f, order, receipt, "24000").json()["invoice_id"]
    ids = {"purchase_order_id": order, "invoice_id": invoice}
    assert (
        procurement.command(
            f, "payments/record/", ids | {"method": "cash", "amount": "24000"}
        ).status_code
        == 201
    )
    line = procurement.read(f, "receipts/lines", order)[0]
    returned = procurement.command(
        f,
        "returns/create/",
        {
            "purchase_order_id": order,
            "receipt_line_id": line["id"],
            "quantity": "1",
            "reason": "Damaged",
        },
    ).json()["return_id"]

    def detail():
        return write(owner, base + "payables/", {"receipt_id": receipt}).json()

    assert Decimal(detail()["returns"][0]["remaining"]) == 12000
    credit = ids | {
        "purchase_return_id": returned,
        "expected_paid": "24000",
        "expected_credited": "0",
        "amount": "12000",
        "confirmed": True,
        "credit_reference": "CN-2",
    }
    key = str(uuid4())
    assert (
        command(
            owner, base, "supplier-credits/", credit | {"amount": "12000.01"}, key
        ).status_code
        == 409
    )
    assert command(owner, base, "supplier-credits/", credit, key).status_code == 201
    replay = command(owner, base, "supplier-credits/", credit, key)
    assert replay.status_code == 200
    assert (
        command(owner, base, "resolve/", {}, key).json()["credit_id"]
        == replay.json()["credit_id"]
    )
    result = detail()
    assert Decimal(result["returns"][0]["remaining"]) == 0
    assert Decimal(result["recoverable"]) == 12000
    assert Decimal(result["outstanding"]) == 0
    assert len(result["entries"]) == 2
    assert result["items"][0]["status"] == "supplier_credit_due"
    procurement.assert_integrity(f)


def test_manager_can_only_receive_open_assigned_orders_and_recover_while_assigned():
    f = procurement.prepare()
    org, owner = f["org"], f["owner"]
    base = endpoint(org) + "counter/"
    branches = f"/api/v1/organizations/{org}/branches/"
    assigned = owner.get(branches).json()[0]["id"]
    other = write(owner, branches, {"name": "Secondary", "code": "SECOND"}).json()["id"]
    restricted = inventory.create_warehouse(owner, org, branch_id=other, code="SECOND")
    order = procurement.placed_order(f, 5)
    hidden = procurement.placed_order(f | {"warehouse": restricted}, 7)
    procurement.create_order(f)

    def member(role):
        user, _, email = create_actor()
        _, token = invite_existing(
            owner, org, email, role=role, scope="assigned", branch_ids=[assigned]
        )
        assert accept_invitation(user, token).status_code == 201
        return user, email

    manager, email = member("manager")
    cashier, _ = member("staff")

    def lookup(resource, client=manager, **query):
        return write(client, base + "receiving/", {"resource": resource, **query})

    assert lookup("orders", cashier).status_code == 403
    assert lookup("customers").status_code == 400
    assert [r["id"] for r in lookup("orders").json()["items"]] == [order]
    assert lookup("orders", search=hidden).json()["items"] == []
    assert lookup("lines", purchase_order_id=hidden).status_code == 403
    details = {"purchase_order_id": order}
    (line,) = lookup("lines", **details).json()["items"]
    assert Decimal(line["remaining"]) == 5 and Decimal(line["unit_cost"]) == 12000
    delivery = procurement.receipt_payload(
        f,
        order,
        2,
        expenses=[
            {
                "expense_type": "freight",
                "amount": "500",
                "charged_by_supplier": False,
                "description": "Handling",
            }
        ],
    ) | {"confirmed": True}
    key = str(uuid4())

    def receive(client):
        return command(client, base, "supplier-receipts/", delivery, key)

    assert receive(cashier).status_code == 403
    assert (
        command(
            manager, base, "supplier-receipts/", delivery | {"confirmed": False}
        ).status_code
        == 400
    )
    assert (
        command(
            manager,
            base,
            "supplier-receipts/",
            delivery | {"purchase_order_id": hidden},
        ).status_code
        == 403
    )
    assert sorted(compete(manager, [receive, receive])) == [200, 201]
    outcome = command(manager, base, "resolve/", {}, key).json()
    assert outcome == receive(manager).json()
    assert outcome["warehouse_id"] == str(f["warehouse"]) and outcome["receipt_id"]
    assert Decimal(inventory.balance(f, private=True)["inventory_value"]) == 24500
    assert Decimal(lookup("lines", **details).json()["items"][0]["remaining"]) == 3
    assert command(manager, base, "supplier-receipts/", delivery).status_code == 409
    assert (
        command(
            manager,
            base,
            "supplier-receipts/",
            delivery | {"delivery_reference": "changed"},
            key,
        ).status_code
        == 409
    )
    members = write(owner, endpoint(org) + "register/", {"resource": "members"}).json()[
        "items"
    ]
    row = next(r for r in members if r["email"] == email)
    assert (
        command(
            owner,
            endpoint(org),
            "operations/member_edit/",
            {
                "confirmed": True,
                "principal_id": row["principal_id"],
                "updated_at": row["updated_at"],
                "role_code": "manager",
                "status": "active",
                "branch_scope": "assigned",
                "branch_ids": [other],
            },
        ).status_code
        == 201
    )
    assert lookup("lines", **details).status_code == 403
    assert receive(manager).status_code == 403
    assert command(manager, base, "resolve/", {}, key).status_code == 403
    assert [r["id"] for r in lookup("orders").json()["items"]] == [hidden]
    procurement.assert_integrity(f)
