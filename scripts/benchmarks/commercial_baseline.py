import argparse
import getpass
import math
import statistics
import time
from uuid import UUID, uuid4

from scripts.smoke import inventory_demo as api


def benchmark(path, samples):
    timings = []

    # Warm-up requests.

    for _ in range(3):
        api.request(path)

    for _ in range(samples):
        started = time.perf_counter()

        api.request(path)

        timings.append((time.perf_counter() - started) * 1000)

    timings.sort()

    p95 = timings[math.ceil(len(timings) * 0.95) - 1]

    return {
        "samples": len(timings),
        "minimum_ms": round(min(timings), 2),
        "median_ms": round(statistics.median(timings), 2),
        "p95_ms": round(p95, 2),
        "maximum_ms": round(max(timings), 2),
    }


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--samples",
        type=int,
        default=30,
    )

    args = parser.parse_args()

    if not 10 <= args.samples <= 500:
        raise SystemExit("Use 10 to 500 samples.")

    email = input("Development account email: ")
    password = getpass.getpass("Password: ")

    api.csrf_token = api.request("/auth/csrf/")["csrf_token"]

    login = api.request(
        "/auth/login/",
        {
            "email": email,
            "password": password,
        },
    )

    del password

    api.csrf_token = login["csrf_token"]

    organizations = api.request("/organizations/")

    if organizations:
        print("Development organizations:")
        for row in organizations:
            print(
                f"{row['organization_id']} - {row['display_name']} ({row['role_code']})"
            )

        organization = input(
            "Development organization UUID (press Enter to create a new one): "
        ).strip()

    else:
        organization = ""

    if not organization:
        suffix = uuid4().hex[:8]
        created = api.request(
            "/organizations/onboard/",
            {
                "slug": f"baseline-{suffix}",
                "display_name": "Development Baseline Organization",
                "business_type": "retail",
                "base_currency": "TZS",
                "timezone": "Africa/Dar_es_Salaam",
                "branch_name": "Development Main Branch",
            },
            idempotent=True,
        )
        organization = str(created["organization_id"])
        print(f"Created development organization: {organization}")
    else:
        organization = str(UUID(organization))

    base = f"/organizations/{organization}/"

    for resource in [
        "catalog/products/",
        "inventory/balances/",
        "sales/transactions/",
    ]:
        print(
            resource,
            benchmark(
                base + resource,
                args.samples,
            ),
        )

    api.request("/auth/logout/", {})


if __name__ == "__main__":
    main()
