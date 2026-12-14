import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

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

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("CI_CATALOG_TESTS") != "1",
        reason="Requires disposable CI database.",
    ),
]


def catalog_url(organization_id):
    return f"/api/v1/organizations/{organization_id}/catalog/"


def create_product(client, base, name="Test Fragrance"):
    response = write(
        client,
        base + "products/",
        {
            "name": name,
            "brand": "Test Brand",
        },
    )

    assert response.status_code == 201, response.json()

    return response.json()["id"]


def create_variant(client, base, product_id, sku=None):
    response = write(
        client,
        base + "variants/create/",
        {
            "product_id": product_id,
            "sku": sku or uuid4().hex.upper(),
            "name": "50 ml",
            "unit_code": "EA",
        },
    )

    assert response.status_code == 201, response.json()

    return response.json()["id"]


def create_price(
    client,
    base,
    variant_id,
    revision=0,
    price="25000.1250",
):
    return write(
        client,
        base + f"variants/{variant_id}/prices/create/",
        {
            "expected_revision": revision,
            "selling_price": price,
            "acquisition_cost": "12000.5000",
            "reason": "Catalogue integration test",
        },
    )


def change_status(
    client,
    base,
    resource,
    resource_id,
    status,
    version,
):
    return write(
        client,
        base + f"{resource}/{resource_id}/status/",
        {
            "status": status,
            "expected_version": version,
        },
        method="put",
    )


def test_product_lifecycle_and_price_history():
    owner, _, _ = create_actor()
    org = create_business(owner)
    base = catalog_url(org)

    product = create_product(owner, base)
    variant = create_variant(owner, base, product, "OUD-050")

    # Product without an active variant cannot activate.

    assert (
        change_status(owner, base, "products", product, "active", 1).status_code == 400
    )

    # Variant without a price cannot activate.

    assert (
        change_status(owner, base, "variants", variant, "active", 1).status_code == 400
    )

    first_price = create_price(owner, base, variant)

    assert first_price.status_code == 201
    assert first_price.json()["revision"] == 1

    assert (
        change_status(owner, base, "variants", variant, "active", 1).status_code == 200
    )

    assert (
        change_status(owner, base, "products", product, "active", 1).status_code == 200
    )

    variants = owner.get(base + f"products/{product}/variants/").json()

    assert variants[0]["is_sellable"] is True

    assert variants[0]["selling_price"] == "25000.1250"

    # Preserve the original price while adding revision 2.

    second_price = create_price(
        owner,
        base,
        variant,
        revision=1,
        price="28000.0000",
    )

    assert second_price.status_code == 201

    history = owner.get(base + f"variants/{variant}/prices/").json()

    assert [row["revision"] for row in history] == [2, 1]

    assert history[0]["selling_price"] == "28000.0000"
    assert history[1]["selling_price"] == "25000.1250"

    # A stale revision cannot overwrite newer pricing.

    assert create_price(owner, base, variant, revision=1).status_code == 409

    # Cannot deactivate the last active variant.

    assert (
        change_status(owner, base, "variants", variant, "inactive", 2).status_code
        == 400
    )

    # Deactivate parent, then deactivate variant.

    assert (
        change_status(owner, base, "products", product, "inactive", 2).status_code
        == 200
    )

    assert (
        change_status(owner, base, "variants", variant, "inactive", 2).status_code
        == 200
    )

    assert (
        change_status(owner, base, "products", product, "archived", 3).status_code
        == 200
    )

    # Archived products cannot reactivate.

    assert (
        change_status(owner, base, "products", product, "active", 4).status_code == 400
    )

    assert create_price(owner, base, variant, revision=2).status_code == 400


def test_catalogue_permissions_and_cost_confidentiality():
    owner, _, _ = create_actor()
    outsider, _, _ = create_actor()
    staff, _, email = create_actor()

    org = create_business(owner)
    other_org = create_business(outsider)

    base = catalog_url(org)
    other_base = catalog_url(other_org)

    product = create_product(owner, base)
    variant = create_variant(owner, base, product)

    assert create_price(owner, base, variant).status_code == 201

    _, invitation = invite_existing(
        owner,
        org,
        email,
        role="staff",
    )

    assert accept_invitation(staff, invitation).status_code == 201

    assert staff.get(base + "products/").status_code == 200

    visible = staff.get(base + "variants/").json()

    assert len(visible) == 1
    assert "acquisition_cost" not in visible[0]

    public_history = staff.get(base + f"variants/{variant}/prices/").json()

    assert "acquisition_cost" not in public_history[0]
    assert "reason" not in public_history[0]

    assert staff.get(base + f"variants/{variant}/cost-history/").status_code == 403

    private_history = owner.get(base + f"variants/{variant}/cost-history/").json()

    assert private_history[0]["acquisition_cost"] == "12000.5000"

    assert staff.get(base + "suppliers/").status_code == 403

    assert staff.get(base + "events/").status_code == 403

    assert (
        write(
            staff,
            base + "products/",
            {"name": "Unauthorized Product"},
        ).status_code
        == 403
    )

    assert create_price(staff, base, variant, revision=1).status_code == 403

    assert outsider.get(base + "products/").status_code == 403

    assert outsider.get(other_base + "products/").json() == []

    # Owning another organization cannot authorize
    # creation of variants under foreign products.

    assert (
        write(
            outsider,
            other_base + "variants/create/",
            {
                "product_id": product,
                "sku": "CROSS-TENANT",
            },
        ).status_code
        == 400
    )


def test_attribute_supplier_and_media_integrity():
    owner, _, _ = create_actor()
    org = create_business(owner)
    base = catalog_url(org)

    product = create_product(owner, base)
    variant = create_variant(owner, base, product)

    definition = write(
        owner,
        base + "attributes/create/",
        {
            "code": "volume",
            "name": "Bottle Volume",
            "applies_to": "variant",
            "value_type": "number",
            "unit_code": "ML",
        },
    )

    assert definition.status_code == 201

    attribute = definition.json()["id"]

    attribute_url = base + f"variants/{variant}/attributes/set/"

    assert (
        write(
            owner,
            attribute_url,
            {
                "attribute_id": attribute,
                "value": "fifty",
            },
            method="put",
        ).status_code
        == 400
    )

    assert (
        write(
            owner,
            attribute_url,
            {
                "attribute_id": attribute,
                "value": 50,
            },
            method="put",
        ).status_code
        == 200
    )

    # Variant attribute cannot be applied to product.

    assert (
        write(
            owner,
            base + f"products/{product}/attributes/set/",
            {
                "attribute_id": attribute,
                "value": 50,
            },
            method="put",
        ).status_code
        == 400
    )

    values = owner.get(base + f"variants/{variant}/attributes/").json()

    assert values[0]["value"] == 50

    suppliers = []

    for code in ["SUPPLIER-A", "SUPPLIER-B"]:
        response = write(
            owner,
            base + "suppliers/create/",
            {
                "code": code,
                "name": code,
            },
        )

        assert response.status_code == 201

        suppliers.append(response.json()["id"])

        link = write(
            owner,
            base + "variant-suppliers/link/",
            {
                "variant_id": variant,
                "supplier_id": suppliers[-1],
                "lead_time_days": 7,
                "is_preferred": True,
            },
        )

        assert link.status_code == 201

    links = owner.get(base + f"variants/{variant}/suppliers/").json()

    preferred = [row["supplier_id"] for row in links if row["is_preferred"]]

    assert preferred == [suppliers[-1]]

    media = write(
        owner,
        base + "media/create/",
        {
            "product_id": product,
            "content_type": "image/webp",
            "byte_size": 5000,
            "checksum_sha256": "a" * 64,
            "alt_text": "Test perfume bottle",
        },
    )

    assert media.status_code == 201
    assert media.json()["status"] == "pending"

    records = owner.get(base + f"products/{product}/media/").json()

    assert records[0]["object_key"].startswith(f"{org}/catalog/")

    assert records[0]["status"] == "pending"


def test_concurrent_price_updates():
    owner, _, _ = create_actor()
    org = create_business(owner)
    base = catalog_url(org)

    product = create_product(owner, base)
    variant = create_variant(owner, base, product)

    session_key = owner.cookies[settings.SESSION_COOKIE_NAME].value

    clients = [new_client(), new_client()]

    for client in clients:
        client.cookies[settings.SESSION_COOKIE_NAME] = session_key

    def attempt(client):
        try:
            response = create_price(
                client,
                base,
                variant,
                revision=0,
            )

            return response.status_code

        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attempt, clients))

    assert sorted(results) == [201, 409]

    history = owner.get(base + f"variants/{variant}/prices/").json()

    assert len(history) == 1
    assert history[0]["revision"] == 1


def test_catalogue_audit_and_csrf():
    owner, owner_id, _ = create_actor()
    org = create_business(owner)
    base = catalog_url(org)

    denied = owner.post(
        base + "products/",
        data={"name": "CSRF Test"},
        content_type="application/json",
    )

    assert denied.status_code == 403

    product = create_product(owner, base)
    variant = create_variant(owner, base, product)

    price_response = create_price(owner, base, variant)

    assert price_response.status_code == 201

    request_id = price_response["X-Request-ID"]

    events = owner.get(base + "events/").json()

    pricing_events = [
        event for event in events if event["event"] == "variant_prices.insert"
    ]

    assert len(pricing_events) == 1

    event = pricing_events[0]

    assert event["actor_principal_id"] == owner_id

    assert event["request_id"].replace("-", "") == request_id

    assert event["details"]["price_revision"] == "1"

    assert "acquisition_cost" not in event["details"]
