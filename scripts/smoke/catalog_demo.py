import getpass
import http.cookiejar
import json
import urllib.error
import urllib.request
from uuid import UUID, uuid4

BASE = "http://127.0.0.1:8000/api/v1"

client = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(
        http.cookiejar.CookieJar()
    )
)

csrf_token = None


def request(path, data=None, method=None):
    headers = {}

    body = None

    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"

        if csrf_token:
            headers["X-CSRFToken"] = csrf_token

    req = urllib.request.Request(
        BASE + path,
        data=body,
        headers=headers,
        method=method,
    )

    try:
        with client.open(req) as response:
            content = response.read()

            return (
                json.loads(content)
                if content
                else None
            )

    except urllib.error.HTTPError as exc:
        response_body = exc.read().decode("utf-8")

        if path == "/auth/login/" and exc.code == 403:
            print(
                "Login was rejected. There is no seeded development account. "
                "Invite this email, activate it with the token in "
                "backend/.mailbox, and retry with the password you set."
            )

        print("HTTP failure:", exc.code)
        print(response_body)
        raise SystemExit(1) from exc


def main():
    global csrf_token

    email = input("Invited and activated account email: ").strip()

    password = getpass.getpass("Password: ")

    csrf_token = request(
        "/auth/csrf/"
    )["csrf_token"]

    result = request(
        "/auth/login/",
        {
            "email": email,
            "password": password,
        },
    )

    csrf_token = result["csrf_token"]

    del password

    organizations = request("/organizations/")

    for org in organizations:
        print(
            org["organization_id"],
            org["display_name"],
            org["role_code"],
        )

    if not organizations:
        request("/auth/logout/", {})
        raise SystemExit(
            "This account has no organization memberships. "
            "Create an organization at /api/v1/organizations/onboard/ "
            "or ask an organization owner to invite this account, then retry."
        )

    organization_id_input = input(
        "Development organization UUID: "
    ).strip()

    try:
        organization_id = str(UUID(organization_id_input))
    except ValueError:
        request("/auth/logout/", {})
        raise SystemExit(
            "Invalid organization UUID. Copy the complete UUID printed above."
        ) from None

    base = (
        f"/organizations/{organization_id}/catalog/"
    )

    confirmation = input(
        "Create clearly labelled TEST catalogue records? "
        "Type YES: "
    )

    if confirmation != "YES":
        request("/auth/logout/", {})
        return

    suffix = uuid4().hex[:8]

    category = request(
        base + "categories/create/",
        {
            "code": f"test-perfumes-{suffix}",
            "name": "Perfumes — Development Test",
        },
    )["id"]

    product = request(
        base + "products/",
        {
            "category_id": category,
            "name": "Oud Collection — Test",
            "brand": "Test Brand",
            "description": (
                "Development-only catalogue verification."
            ),
        },
    )

    product_id = product["id"]

    variant = request(
        base + "variants/create/",
        {
            "product_id": product_id,
            "sku": f"TEST-OUD-050-{suffix.upper()}",
            "name": "50 ml",
            "unit_code": "EA",
        },
    )

    variant_id = variant["id"]

    family_attribute = request(
        base + "attributes/create/",
        {
            "code": f"fragrance_family_{suffix}",
            "name": "Fragrance Family",
            "applies_to": "product",
            "value_type": "choice",
            "allowed_values": [
                "Woody",
                "Floral",
                "Fresh",
                "Amber",
            ],
        },
    )["id"]

    request(
        base + f"products/{product_id}/attributes/set/",
        {
            "attribute_id": family_attribute,
            "value": "Woody",
        },
        method="PUT",
    )

    volume_attribute = request(
        base + "attributes/create/",
        {
            "code": f"volume_{suffix}",
            "name": "Bottle Volume",
            "applies_to": "variant",
            "value_type": "number",
            "unit_code": "ML",
        },
    )["id"]

    request(
        base + f"variants/{variant_id}/attributes/set/",
        {
            "attribute_id": volume_attribute,
            "value": 50,
        },
        method="PUT",
    )

    request(
        base + f"variants/{variant_id}/prices/create/",
        {
            "expected_revision": 0,
            "selling_price": "25000.0000",
            "acquisition_cost": "13000.0000",
            "reason": "Development test pricing",
        },
    )

    request(
        base + f"variants/{variant_id}/status/",
        {
            "status": "active",
            "expected_version": 1,
        },
        method="PUT",
    )

    request(
        base + f"products/{product_id}/status/",
        {
            "status": "active",
            "expected_version": 1,
        },
        method="PUT",
    )

    variants = request(
        base + f"products/{product_id}/variants/"
    )

    assert variants[0]["is_sellable"] is True

    print("\nActive commercial item:")

    print(json.dumps(variants, indent=2))

    print("\nPrice history:")

    print(
        json.dumps(
            request(
                base + f"variants/{variant_id}/prices/"
            ),
            indent=2,
        )
    )

    # Retain the development test item as history,
    # but prevent it from becoming genuine inventory.

    request(
        base + f"products/{product_id}/status/",
        {
            "status": "inactive",
            "expected_version": 2,
        },
        method="PUT",
    )

    request(
        base + f"variants/{variant_id}/status/",
        {
            "status": "inactive",
            "expected_version": 2,
        },
        method="PUT",
    )

    request(
        base + f"products/{product_id}/status/",
        {
            "status": "archived",
            "expected_version": 3,
        },
        method="PUT",
    )

    request("/auth/logout/", {})

    print("\nCatalogue smoke test completed.")
    print("Development test product archived.")


if __name__ == "__main__":
    main()
