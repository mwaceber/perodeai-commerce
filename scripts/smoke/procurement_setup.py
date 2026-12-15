import getpass
from decimal import Decimal
from uuid import uuid4

import inventory_demo as api


def main():
    email = input("Development account email: ").strip()
    password = getpass.getpass("Password: ")

    try:
        api.csrf_token = api.request("/auth/csrf/")["csrf_token"]
        login = api.request(
            "/auth/login/",
            {
                "email": email,
                "password": password,
            },
        )
    finally:
        del password

    api.csrf_token = login["csrf_token"]

    try:
        confirmation = input(
            "Create a dedicated development organization and empty "
            "procurement fixtures? Type CREATE: "
        ).strip()

        if confirmation != "CREATE":
            print("Setup cancelled; no development records were created.")
            return

        suffix = uuid4().hex[:8]
        organization = api.request(
            "/organizations/onboard/",
            {
                "slug": f"procurement-dev-{suffix}",
                "display_name": "Development Procurement Test",
                "business_type": "retail",
                "base_currency": "TZS",
                "timezone": "Africa/Dar_es_Salaam",
                "branch_name": "Development Main Branch",
            },
            idempotent=True,
        )
        organization_id = organization["organization_id"]
        organization_base = f"/organizations/{organization_id}/"
        catalog = organization_base + "catalog/"
        inventory = organization_base + "inventory/"

        branches = api.request(organization_base + "branches/")
        branch = next(
            (row for row in branches if row["status"] == "active"),
            None,
        )

        if branch is None:
            raise RuntimeError("Onboarded organization has no active branch.")

        supplier = api.request(
            catalog + "suppliers/create/",
            {
                "code": f"DEV-PERFUME-{suffix.upper()}",
                "name": f"Development Perfume Supplier {suffix.upper()}",
                "email": "",
                "phone": "",
            },
        )
        supplier_id = supplier["id"]
        supplier_record = next(
            (
                row
                for row in api.request(catalog + "suppliers/")
                if row["id"] == supplier_id
            ),
            None,
        )

        if supplier_record is None or not supplier_record["is_active"]:
            raise RuntimeError("The development supplier was not created as active.")

        category = api.request(
            catalog + "categories/create/",
            {
                "code": f"dev-perfumes-{suffix}",
                "name": "Development Perfumes",
                "description": "Development-only test category.",
            },
        )

        product = api.request(
            catalog + "products/",
            {
                "category_id": category["id"],
                "name": "Development Test Perfume",
                "brand": "Development Test",
                "description": "Fictional perfume for procurement testing.",
                "product_type": "physical",
            },
        )
        variant = api.request(
            catalog + "variants/create/",
            {
                "product_id": product["id"],
                "sku": f"DEV-PERFUME-{suffix.upper()}",
                "name": "50 ml",
                "unit_code": "EA",
            },
        )
        variant_id = variant["id"]

        api.request(
            catalog + f"variants/{variant_id}/prices/create/",
            {
                "expected_revision": 0,
                "selling_price": "25000.0000",
                "acquisition_cost": None,
                "reason": "Development procurement test setup",
            },
        )
        api.request(
            catalog + f"variants/{variant_id}/status/",
            {
                "status": "active",
                "expected_version": 1,
            },
            method="PUT",
        )
        api.request(
            catalog + f"products/{product['id']}/status/",
            {
                "status": "active",
                "expected_version": 1,
            },
            method="PUT",
        )

        variant_record = next(
            (
                row
                for row in api.request(catalog + f"products/{product['id']}/variants/")
                if row["id"] == variant_id
            ),
            None,
        )

        if (
            variant_record is None
            or not variant_record["is_sellable"]
            or Decimal(variant_record["selling_price"]) != Decimal("25000")
        ):
            raise RuntimeError(
                "The perfume variant is not active and sellable at TSh 25,000."
            )

        warehouse = api.request(
            inventory + "warehouses/create/",
            {
                "branch_id": branch["id"],
                "code": f"DEV-WH-{suffix.upper()}",
                "name": "Development Procurement Warehouse",
                "warehouse_type": "storage",
            },
            idempotent=True,
        )
        item = api.request(
            inventory + "items/create/",
            {
                "variant_id": variant_id,
                "tracking_mode": "none",
            },
            idempotent=True,
        )
        lot_id = item["default_lot_id"]

        balances = api.request(
            inventory + f"balances/?warehouse_id={warehouse['warehouse_id']}"
        )
        lot_balance = next(
            (row for row in balances if row["lot_id"] == lot_id),
            None,
        )

        if lot_balance is not None and (
            Decimal(lot_balance["on_hand"]) != 0
            or Decimal(lot_balance["reserved"]) != 0
        ):
            raise RuntimeError("The development inventory lot is not empty.")

        print("\nDevelopment procurement setup complete:")
        print("Organization UUID:", organization_id)
        print("Supplier UUID:", supplier_id)
        print("Category UUID:", category["id"])
        print("Product UUID:", product["id"])
        print("Active variant UUID:", variant_id)
        print("Selling price: TSh 25,000")
        print("Branch UUID:", branch["id"])
        print("Warehouse UUID:", warehouse["warehouse_id"])
        print("Inventory item UUID:", item["item_id"])
        print("Empty inventory lot UUID:", lot_id)
        print("No stock was received; procurement_demo.py was not run.")

    finally:
        api.request("/auth/logout/", {})


if __name__ == "__main__":
    main()
