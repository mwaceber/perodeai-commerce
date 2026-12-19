import os
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from tests.integration.test_business_management import write
from tests.integration.test_integrity import (
    assert_integrity,
    compete,
    database_connection,
)
from tests.integration.test_inventory import (
    balance,
    setup_inventory,
)
from tests.integration.test_sales import (
    complete,
    confirmed_sale,
    sales_url,
)
from tests.integration.test_sales import read as read_sales

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("CI_PROCUREMENT_TESTS") != "1",
        reason="Requires disposable CI database.",
    ),
]


def procurement_url(org):
    return f"/api/v1/organizations/{org}/procurement/"


def command(f, route, payload, *, client=None, key=None):
    return write(
        client or f["owner"],
        f["procurement"] + route,
        payload,
        HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
    )


def read(f, resource, order=None, client=None):
    params = {}

    if order is not None:
        params["purchase_order_id"] = order

    response = (client or f["owner"]).get(
        f["procurement"] + resource + "/",
        params,
    )

    assert response.status_code == 200, response.json()

    return response.json()


def create_test_supplier(f):
    response = write(
        f["owner"],
        f"/api/v1/organizations/{f['org']}/catalog/suppliers/create/",
        {
            "code": "SUP-" + uuid4().hex[:8].upper(),
            "name": "Development Supplier " + uuid4().hex[:8],
        },
    )

    assert response.status_code == 201, response.json()

    return str(response.json()["id"])


def prepare():
    return configure_supplier(setup_inventory())


def configure_supplier(f):
    f["procurement"] = procurement_url(f["org"])
    f["sales"] = sales_url(f["org"])

    f["supplier"] = create_test_supplier(f)

    result = command(
        f,
        "suppliers/configure/",
        {
            "supplier_id": f["supplier"],
            "payment_term_days": 30,
            "expected_lead_days": 5,
            "purchasing_enabled": True,
        },
    )

    assert result.status_code == 201, result.json()

    return f


def submit_order(f, quantity, cost="12000.0000"):
    return command(
        f,
        "orders/create/",
        {
            "supplier_id": f["supplier"],
            "warehouse_id": f["warehouse"],
            "expected_delivery_date": (date.today() + timedelta(days=5)).isoformat(),
            "lines": [
                {
                    "variant_id": f["variant"],
                    "quantity": str(quantity),
                    "unit_cost": cost,
                }
            ],
        },
    )


def create_order(f, quantity=50, cost="12000.0000"):
    result = submit_order(f, quantity, cost)
    assert result.status_code == 201, result.json()
    return result.json()["purchase_order_id"]


def placed_order(f, quantity=50, cost="12000.0000"):
    order = create_order(f, quantity, cost)

    for route in ["orders/approve/", "orders/place/"]:
        result = command(
            f,
            route,
            {"purchase_order_id": order},
        )

        assert result.status_code == 201, result.json()

    return order


def receipt_payload(
    f,
    order,
    quantity,
    *,
    expenses=None,
    reference=None,
):
    line = read(f, "orders/lines", order)[0]

    return {
        "purchase_order_id": order,
        "delivery_reference": (reference or "GRN-" + uuid4().hex),
        "lines": [
            {
                "purchase_order_line_id": line["id"],
                "lot_id": f["lot"],
                "quantity": str(quantity),
            }
        ],
        "expenses": expenses or [],
    }


def receive(f, order, quantity, **kwargs):
    return command(
        f,
        "receipts/create/",
        receipt_payload(f, order, quantity, **kwargs),
    )


def invoice(f, order, receipt_id, amount):
    return command(
        f,
        "invoices/create/",
        {
            "purchase_order_id": order,
            "receipt_id": receipt_id,
            "invoice_reference": "INV-" + uuid4().hex,
            "invoice_date": date.today().isoformat(),
            "amount": str(amount),
        },
    )


def test_fractional_count_order_rejected_before_commit():
    f = prepare()
    assert submit_order(f, "0.5").status_code == 400
    assert read(f, "orders") == []
    assert_integrity(f)


def test_inactive_supplier_blocks_new_commitments_but_allows_existing_receipt():
    f = prepare()
    placed = placed_order(f, 1)
    draft = create_order(f, 1)
    approved = create_order(f, 1)
    approval = {"purchase_order_id": approved}
    assert command(f, "orders/approve/", approval).status_code == 201

    response = write(
        f["owner"],
        f"/api/v1/organizations/{f['org']}/catalog/suppliers/{f['supplier']}/",
        {"name": "Inactive supplier", "is_active": False},
        method="put",
    )
    assert response.status_code == 200
    quote = {
        "supplier_id": f["supplier"],
        "variant_id": f["variant"],
        "unit_cost": "12000",
        "minimum_quantity": "1",
    }
    assert command(f, "quotes/create/", quote).status_code == 409
    assert submit_order(f, 1).status_code == 409
    assert (
        command(f, "orders/approve/", {"purchase_order_id": draft}).status_code == 409
    )
    assert command(f, "orders/place/", approval).status_code == 409
    assert command(f, "orders/cancel/", approval).status_code == 201
    assert receive(f, placed, 1).status_code == 201
    assert_integrity(f)


def test_purchase_order_and_partial_receipts():
    f = prepare()

    order = create_order(f, quantity=50)

    assert receive(f, order, 20).status_code == 409

    for route in [
        "orders/approve/",
        "orders/place/",
    ]:
        assert (
            command(
                f,
                route,
                {"purchase_order_id": order},
            ).status_code
            == 201
        )

    first = receive(f, order, 30)

    assert first.status_code == 201

    row = read(f, "orders", order)[0]

    assert row["status"] == "partially_received"

    line = read(f, "orders/lines", order)[0]

    assert Decimal(line["received_quantity"]) == 30
    assert Decimal(line["unreceived_quantity"]) == 20

    excessive = receive(f, order, 21)

    assert excessive.status_code == 409

    assert Decimal(balance(f)["on_hand"]) == 30

    second = receive(f, order, 20)

    assert second.status_code == 201

    assert read(f, "orders", order)[0]["status"] == "received"

    assert Decimal(balance(f)["on_hand"]) == 50

    assert receive(f, order, 1).status_code == 409

    assert_integrity(f)


def test_close_partially_received_order():
    f = prepare()

    order = placed_order(f, quantity=10)

    assert receive(f, order, 6).status_code == 201

    assert (
        command(
            f,
            "orders/cancel/",
            {"purchase_order_id": order},
        ).status_code
        == 409
    )

    assert (
        command(
            f,
            "orders/close-short/",
            {"purchase_order_id": order},
        ).status_code
        == 201
    )

    row = read(f, "orders", order)[0]

    assert row["status"] == "closed_short"

    line = read(f, "orders/lines", order)[0]

    assert Decimal(line["received_quantity"]) == 6
    assert Decimal(line["unreceived_quantity"]) == 4

    assert Decimal(balance(f)["on_hand"]) == 6

    assert receive(f, order, 4).status_code == 409

    assert_integrity(f)


def test_landed_costs_and_supplier_settlement():
    f = prepare()

    order = placed_order(
        f,
        quantity=10,
        cost="12000.0000",
    )

    result = receive(
        f,
        order,
        10,
        expenses=[
            {
                "expense_type": "freight",
                "amount": "10000.00",
                "charged_by_supplier": False,
                "description": "Independent transport",
            },
            {
                "expense_type": "handling",
                "amount": "5000.00",
                "charged_by_supplier": True,
                "description": "Supplier handling charge",
            },
        ],
    )

    assert result.status_code == 201

    receipt_id = result.json()["receipt_id"]

    receipt = read(f, "receipts/costs", order)[0]

    assert Decimal(receipt["merchandise_total"]) == 120000
    assert Decimal(receipt["landed_total"]) == 15000
    assert Decimal(receipt["inventory_total"]) == 135000
    assert Decimal(receipt["invoice_expected"]) == 125000

    stock = balance(f, private=True)

    assert Decimal(stock["on_hand"]) == 10

    assert Decimal(stock["inventory_value"]) == 135000

    # Independent freight must not become
    # debt owed to the merchandise supplier.

    assert invoice(f, order, receipt_id, "135000.00").status_code == 409

    matched = invoice(f, order, receipt_id, "125000.00")

    assert matched.status_code == 201

    invoice_id = matched.json()["invoice_id"]

    payload = {
        "purchase_order_id": order,
        "invoice_id": invoice_id,
        "method": "cash",
        "amount": "100000.00",
    }

    assert command(f, "payments/record/", payload).status_code == 201

    position = read(f, "invoices", order)[0]

    assert Decimal(position["outstanding_amount"]) == 25000

    excessive = {
        **payload,
        "amount": "25000.01",
    }

    assert command(f, "payments/record/", excessive).status_code == 409

    assert (
        command(
            f,
            "payments/record/",
            {**payload, "amount": "25000.00"},
        ).status_code
        == 201
    )

    position = read(f, "invoices", order)[0]

    assert position["payment_status"] == "settled"

    assert Decimal(position["outstanding_amount"]) == 0

    assert_integrity(f)


def test_purchase_return_and_supplier_credit():
    f = prepare()

    order = placed_order(f, quantity=10)

    result = receive(
        f,
        order,
        10,
        expenses=[
            {
                "expense_type": "freight",
                "amount": "10000.00",
                "charged_by_supplier": False,
                "description": "Development transport",
            }
        ],
    )

    assert result.status_code == 201

    invoiced = invoice(
        f,
        order,
        result.json()["receipt_id"],
        "120000.00",
    )

    assert invoiced.status_code == 201

    invoice_id = invoiced.json()["invoice_id"]

    line = read(f, "receipts/lines", order)[0]

    returned = command(
        f,
        "returns/create/",
        {
            "purchase_order_id": order,
            "receipt_line_id": line["id"],
            "quantity": "2",
            "reason": "Defective merchandise",
        },
    )

    assert returned.status_code == 201

    history = read(f, "returns", order)[0]

    assert Decimal(history["inventory_value_removed"]) == 26000

    assert Decimal(history["maximum_supplier_credit"]) == 24000

    # A physical return does not automatically
    # recognize a confirmed supplier credit.

    position = read(f, "invoices", order)[0]

    assert Decimal(position["outstanding_amount"]) == 120000

    credit = {
        "purchase_order_id": order,
        "invoice_id": invoice_id,
        "purchase_return_id": returned.json()["return_id"],
        "credit_reference": uuid4().hex,
        "amount": "24000.01",
    }

    assert command(f, "credits/record/", credit).status_code == 409

    credit["amount"] = "24000.00"

    assert command(f, "credits/record/", credit).status_code == 201

    position = read(f, "invoices", order)[0]

    assert Decimal(position["outstanding_amount"]) == 96000

    stock = balance(f, private=True)

    assert Decimal(stock["on_hand"]) == 8

    assert Decimal(stock["inventory_value"]) == 104000

    assert_integrity(f)


def test_procurement_inventory_and_sales_profit():
    f = prepare()

    order = placed_order(f, quantity=10)

    assert (
        receive(
            f,
            order,
            10,
            expenses=[
                {
                    "expense_type": "freight",
                    "amount": "10000.00",
                    "charged_by_supplier": False,
                    "description": "Acquisition transportation",
                }
            ],
        ).status_code
        == 201
    )

    sale = confirmed_sale(f, 3)

    assert complete(f, sale).status_code == 201

    stock = balance(f, private=True)

    assert Decimal(stock["on_hand"]) == 7

    assert Decimal(stock["inventory_value"]) == 91000

    profit = read_sales(f, "profit", sale)[0]

    assert Decimal(profit["original_cogs"]) == 39000

    revenue = Decimal(profit["net_revenue"])

    assert Decimal(profit["gross_profit"]) == revenue - Decimal("39000")

    assert_integrity(f)


def test_receipt_idempotency_and_reference_uniqueness():
    f = prepare()

    order = placed_order(f, quantity=20)

    payload = receipt_payload(f, order, 5)

    key = str(uuid4())

    first = command(
        f,
        "receipts/create/",
        payload,
        key=key,
    )

    assert first.status_code == 201

    replay = command(
        f,
        "receipts/create/",
        payload,
        key=key,
    )

    assert replay.status_code == 200

    assert replay.json()["receipt_id"] == first.json()["receipt_id"]

    changed = {
        **payload,
        "lines": [
            {
                **payload["lines"][0],
                "quantity": "6",
            }
        ],
    }

    assert (
        command(
            f,
            "receipts/create/",
            changed,
            key=key,
        ).status_code
        == 409
    )

    # Same delivery reference, different key.

    assert (
        command(
            f,
            "receipts/create/",
            payload,
        ).status_code
        == 409
    )

    assert Decimal(balance(f)["on_hand"]) == 5

    assert_integrity(f)


def test_concurrent_receipts_cannot_over_receive():
    f = prepare()

    order = placed_order(f, quantity=10)

    first = receipt_payload(f, order, 7)
    second = receipt_payload(f, order, 7)

    results = compete(
        f["owner"],
        [
            lambda client: command(
                f,
                "receipts/create/",
                first,
                client=client,
            ),
            lambda client: command(
                f,
                "receipts/create/",
                second,
                client=client,
            ),
        ],
    )

    assert sorted(results) == [201, 409]

    assert Decimal(balance(f)["on_hand"]) == 7

    line = read(f, "orders/lines", order)[0]

    assert Decimal(line["received_quantity"]) == 7
    assert Decimal(line["unreceived_quantity"]) == 3

    assert_integrity(f)


def test_concurrent_supplier_payments():
    f = prepare()

    order = placed_order(
        f,
        quantity=10,
        cost="10000.0000",
    )

    received = receive(f, order, 10)

    assert received.status_code == 201

    invoiced = invoice(
        f,
        order,
        received.json()["receipt_id"],
        "100000.00",
    )

    assert invoiced.status_code == 201

    payload = {
        "purchase_order_id": order,
        "invoice_id": invoiced.json()["invoice_id"],
        "method": "cash",
        "amount": "70000.00",
    }

    def pay(client):
        return command(
            f,
            "payments/record/",
            payload,
            client=client,
        )

    results = compete(
        f["owner"],
        [pay, pay],
    )

    assert sorted(results) == [201, 409]

    position = read(f, "invoices", order)[0]

    assert Decimal(position["paid_amount"]) == 70000

    assert Decimal(position["outstanding_amount"]) == 30000

    assert_integrity(f)


def test_failed_procurement_outbox_rolls_back_receipt():
    f = prepare()

    order = placed_order(f, quantity=10)

    payload = receipt_payload(f, order, 5)

    from psycopg import sql

    with database_connection("perodeai_admin") as admin:
        admin.execute(
            """
            CREATE FUNCTION operations.ci_fail_procurement()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            AS $function$
            BEGIN
                IF NEW.organization_id::TEXT = TG_ARGV[0]
                   AND NEW.source_domain = 'procurement'
                   AND NEW.event_type = 'receipt.create'
                THEN
                    RAISE EXCEPTION
                        'Injected procurement failure'
                        USING ERRCODE = '23505';
                END IF;

                RETURN NEW;
            END;
            $function$;
            """
        )

        try:
            admin.execute(
                sql.SQL(
                    """
                    CREATE TRIGGER ci_fail_procurement

                    BEFORE INSERT
                    ON operations.commercial_outbox

                    FOR EACH ROW

                    EXECUTE FUNCTION
                        operations.ci_fail_procurement({})
                    """
                ).format(sql.Literal(str(f["org"])))
            )

            failed = command(
                f,
                "receipts/create/",
                payload,
            )

            assert failed.status_code == 409

            assert read(f, "receipts", order) == []

            line = read(f, "orders/lines", order)[0]

            assert Decimal(line["received_quantity"]) == 0

            assert read(f, "orders", order)[0]["status"] == "ordered"

            movement_count = admin.execute(
                """
                SELECT COUNT(*)

                FROM commerce_inventory.inventory_operations

                WHERE organization_id = %s::UUID

                  AND operation_type = 'purchase.receipt'
                """,
                [f["org"]],
            ).fetchone()[0]

            assert movement_count == 0

        finally:
            admin.execute(
                """
                DROP TRIGGER IF EXISTS ci_fail_procurement
                ON operations.commercial_outbox
                """
            )

            admin.execute(
                """
                DROP FUNCTION
                    operations.ci_fail_procurement()
                """
            )

    successful = command(
        f,
        "receipts/create/",
        payload,
    )

    assert successful.status_code == 201

    assert Decimal(balance(f)["on_hand"]) == 5

    assert_integrity(f)


def test_procurement_authorization():
    from tests.integration.test_business_management import (
        accept_invitation,
        create_actor,
        create_business,
        invite_existing,
    )

    f = prepare()

    draft = create_order(f, quantity=10)

    staff, _, email = create_actor()

    branches = f["owner"].get(f"/api/v1/organizations/{f['org']}/branches/").json()

    branch_id = branches[0]["id"]

    _, token = invite_existing(
        f["owner"],
        f["org"],
        email,
        role="staff",
        scope="assigned",
        branch_ids=[branch_id],
    )

    assert accept_invitation(staff, token).status_code == 201

    # Staff cannot approve purchases.

    assert (
        command(
            f,
            "orders/approve/",
            {"purchase_order_id": draft},
            client=staff,
        ).status_code
        == 403
    )

    for route in [
        "orders/approve/",
        "orders/place/",
    ]:
        assert (
            command(
                f,
                route,
                {"purchase_order_id": draft},
            ).status_code
            == 201
        )

    # Staff cannot access confidential
    # procurement financial reports.

    denied = staff.get(
        f["procurement"] + "orders/costs/",
        {"purchase_order_id": draft},
    )

    assert denied.status_code == 403

    ordinary = read(
        f,
        "orders",
        draft,
        client=staff,
    )[0]

    assert "ordered_merchandise_value" not in ordinary

    # Staff may receive merchandise, but not
    # independently authorize acquisition expenses.

    unauthorized_expense = receipt_payload(
        f,
        draft,
        5,
        expenses=[
            {
                "expense_type": "freight",
                "amount": "1000.00",
                "description": "Unauthorized expense",
            }
        ],
    )

    assert (
        command(
            f,
            "receipts/create/",
            unauthorized_expense,
            client=staff,
        ).status_code
        == 403
    )

    legitimate = receipt_payload(f, draft, 5)

    assert (
        command(
            f,
            "receipts/create/",
            legitimate,
            client=staff,
        ).status_code
        == 201
    )

    outsider, _, _ = create_actor()

    other_org = create_business(outsider)

    assert outsider.get(f["procurement"] + "orders/").status_code == 403

    assert (
        outsider.get(
            procurement_url(other_org) + "orders/lines/",
            {"purchase_order_id": draft},
        ).status_code
        == 403
    )

    assert_integrity(f)
