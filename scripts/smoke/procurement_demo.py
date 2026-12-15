import getpass
import json
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import inventory_demo as api


def uuid_input(label):
    return str(UUID(input(label)))


def main():
    email = input("Development account email: ")
    password = getpass.getpass("Password: ")

    api.csrf_token = api.request(
        "/auth/csrf/"
    )["csrf_token"]

    login = api.request(
        "/auth/login/",
        {
            "email": email,
            "password": password,
        },
    )

    del password

    api.csrf_token = login["csrf_token"]

    try:

        if input(
            "Use only an empty development business. "
            "Type YES to proceed: "
        ) != "YES":
            return

        org = uuid_input("Organization UUID: ")
        supplier = uuid_input("Supplier UUID: ")
        warehouse = uuid_input("Warehouse UUID: ")
        variant = uuid_input("Catalogue variant UUID: ")
        lot = uuid_input("Inventory lot UUID: ")

        base = f"/organizations/{org}/procurement/"

        inventory = (
            f"/organizations/{org}/inventory/"
        )

        sales = f"/organizations/{org}/sales/"

        # The chosen lot must have no opening stock.

        existing = api.request(
            inventory
            + f"balances/?warehouse_id={warehouse}"
        )

        for row in existing:
            if row["lot_id"] == lot:
                assert Decimal(row["on_hand"]) == 0
                assert Decimal(row["reserved"]) == 0

        def command(route, payload):
            return api.request(
                base + route,
                payload,
                idempotent=True,
            )

        command(
            "suppliers/configure/",
            {
                "supplier_id": supplier,
                "payment_term_days": 30,
                "expected_lead_days": 5,
                "purchasing_enabled": True,
            },
        )

        created = command(
            "orders/create/",
            {
                "supplier_id": supplier,
                "warehouse_id": warehouse,
                "expected_delivery_date": (
                    date.today() + timedelta(days=5)
                ).isoformat(),
                "lines": [
                    {
                        "variant_id": variant,
                        "quantity": "50",
                        "unit_cost": "12000.0000",
                    }
                ],
            },
        )

        order = created["purchase_order_id"]

        for route in [
            "orders/approve/",
            "orders/place/",
        ]:
            command(
                route,
                {"purchase_order_id": order},
            )

        line = api.request(
            base + f"orders/lines/?purchase_order_id={order}"
        )[0]

        invoices = []

        for quantity, expense in [
            ("30", "30000.00"),
            ("20", "20000.00"),
        ]:

            received = command(
                "receipts/create/",
                {
                    "purchase_order_id": order,
                    "delivery_reference": (
                        "DEV-GRN-" + uuid4().hex
                    ),
                    "lines": [
                        {
                            "purchase_order_line_id": line["id"],
                            "lot_id": lot,
                            "quantity": quantity,
                        }
                    ],
                    "expenses": [
                        {
                            "expense_type": "freight",
                            "amount": expense,
                            "charged_by_supplier": False,
                            "description": "Development freight",
                        }
                    ],
                },
            )

            invoice = command(
                "invoices/create/",
                {
                    "purchase_order_id": order,
                    "receipt_id": received["receipt_id"],
                    "invoice_reference": (
                        "DEV-INV-" + uuid4().hex
                    ),
                    "invoice_date": date.today().isoformat(),
                    "amount": str(
                        Decimal(quantity) * Decimal("12000")
                    ),
                },
            )

            invoices.append(invoice["invoice_id"])

        command(
            "payments/record/",
            {
                "purchase_order_id": order,
                "invoice_id": invoices[0],
                "method": "cash",
                "amount": "360000.00",
            },
        )

        liabilities = api.request(
            base + f"invoices/?purchase_order_id={order}"
        )

        outstanding = sum(
            Decimal(row["outstanding_amount"])
            for row in liabilities
        )

        assert outstanding == 240000

        print("Outstanding supplier debt:", outstanding)

        # The chosen variant must already have
        # an active selling price of TSh 25,000.

        draft = api.request(
            sales + "drafts/create/",
            {
                "warehouse_id": warehouse,
                "lines": [
                    {
                        "lot_id": lot,
                        "quantity": "3",
                    }
                ],
            },
            idempotent=True,
        )

        sale = draft["sale_id"]

        api.request(
            sales + "confirm/",
            {"sale_id": sale},
            idempotent=True,
        )

        api.request(
            sales + "complete/",
            {
                "sale_id": sale,
                "payments": [
                    {
                        "method": "cash",
                        "amount": "75000.00",
                    }
                ],
            },
            idempotent=True,
        )

        profit = api.request(
            sales + f"profit/?sale_id={sale}"
        )[0]

        assert Decimal(profit["net_revenue"]) == 75000
        assert Decimal(profit["original_cogs"]) == 39000
        assert Decimal(profit["gross_profit"]) == 36000

        stock = api.request(
            inventory
            + f"valuation/?warehouse_id={warehouse}"
        )

        stock = next(
            row
            for row in stock
            if row["lot_id"] == lot
        )

        assert Decimal(stock["on_hand"]) == 47

        assert (
            Decimal(stock["inventory_value"])
            == 611000
        )

        print("\nPurchase order:", order)
        print("\nSupplier position:")
        print(json.dumps(liabilities, indent=2))
        print("\nSales profitability:")
        print(json.dumps(profit, indent=2))
        print("\nInventory:")
        print(json.dumps(stock, indent=2))

        print("\nProcurement smoke test passed.")

    finally:
        api.request("/auth/logout/", {})


if __name__ == "__main__":
    main()