"""Opt-in ClickPesa BillPay. Never follow redirects or forward customer details."""

import json
import os
from decimal import Decimal, InvalidOperation
from http.client import HTTPException, HTTPSConnection

from rest_framework.exceptions import ValidationError

from apps.integrity.transactions import CommercialUnavailable

MISSING_BILL = object()


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CommercialUnavailable()
        result[key] = value
    return result


def _reject_constant(_value):
    raise CommercialUnavailable()


def _matches_amount(value, expected):
    # JSON true compares equal to 1 in Python. Money must be a JSON number.
    return type(value) in (int, Decimal) and value == expected


def call(method, path, headers, payload=None, *, missing=False):
    if (
        os.getenv("DEPLOYMENT_ENV") != "production"
        or os.getenv("CLICKPESA_ENABLED") != "1"
        or os.getenv("DJANGO_SETTINGS_MODULE") != "config.settings.production"
        or os.getenv("GITHUB_ACTIONS") == "true"
    ):
        raise CommercialUnavailable()
    connection = HTTPSConnection("api.clickpesa.com", timeout=5)
    try:
        connection.request(
            method,
            "/third-parties/" + path,
            json.dumps(payload) if payload else None,
            {**headers, "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        if missing and method == "GET" and response.status == 404:
            return MISSING_BILL
        raw = response.read(65537)
        if response.status not in (200, 201) or len(raw) > 65536:
            raise CommercialUnavailable()
        result = json.loads(
            raw,
            parse_float=Decimal,
            parse_constant=_reject_constant,
            object_pairs_hook=_unique_fields,
        )
        if not isinstance(result, (dict, list)):
            raise CommercialUnavailable()
        return result
    except (OSError, ValueError, InvalidOperation, RecursionError, HTTPException):
        raise CommercialUnavailable() from None
    finally:
        connection.close()


def enabled(org):
    return (
        os.getenv("CLICKPESA_ENABLED") == "1"
        and os.getenv("CLICKPESA_ORGANIZATION") == str(org)
        and bool(os.getenv("CLICKPESA_CLIENT_ID") and os.getenv("CLICKPESA_API_KEY"))
    )


def evidence(org, action, order, body):
    if not enabled(org):
        raise ValidationError("BillPay is disabled for this organization.")
    client = os.environ["CLICKPESA_CLIENT_ID"]
    reference = order["reference"]
    amount = Decimal(order["amount"])
    if amount != amount.to_integral_value():
        raise ValidationError("Whole TZS required for BillPay.")
    auth = call(
        "POST",
        "generate-token",
        {"client-id": client, "api-key": os.environ["CLICKPESA_API_KEY"]},
    )
    token = auth.get("token") if isinstance(auth, dict) else None
    if not isinstance(token, str) or not token.startswith("Bearer "):
        raise CommercialUnavailable()
    headers = {"Authorization": token}
    if action == "bill":
        existing = call("GET", "billpay/" + reference, headers, missing=True)
        if existing is MISSING_BILL:
            created = call(
                "POST",
                "billpay/create-order-control-number",
                headers,
                {
                    "billReference": reference,
                    "billPaymentMode": "EXACT",
                    "billAmount": int(amount),
                    "billDescription": "Order " + reference,
                },
            )
            if (
                not isinstance(created, dict)
                or created.get("billPayNumber") != reference
            ):
                raise CommercialUnavailable()
            existing = call("GET", "billpay/" + reference, headers)
        if (
            not isinstance(existing, dict)
            or existing.get("billPayNumber") != reference
            or not _matches_amount(existing.get("billAmount"), amount)
            or existing.get("billPaymentMode") != "EXACT"
            or existing.get("billDescription") != "Order " + reference
        ):
            raise CommercialUnavailable()
        return {"reference": reference}
    rows = call("GET", "payments/" + reference, headers)
    if not isinstance(rows, list):
        raise CommercialUnavailable()
    # Multiple attempts require investigation. Never select a success from
    # ambiguous rows or silently skip malformed evidence.
    if len(rows) != 1 or not isinstance(rows[0], dict):
        raise ValidationError("No unique payment.")
    row = rows[0]
    if row.get("status") not in ("SUCCESS", "SETTLED", "REVERSED", "REFUNDED"):
        raise ValidationError("No verified payment status.")
    if action != "sync" and row["status"] not in ("SUCCESS", "SETTLED"):
        raise ValidationError("Provider returned the funds.")
    if (
        row.get("orderReference") != reference
        or row.get("clientId") != client
        or row.get("paymentReference")
        != (order["payment"] if action == "sync" else body["payment"])
        or row.get("collectedCurrency") != "TZS"
        or not _matches_amount(row.get("collectedAmount"), amount)
    ):
        raise ValidationError("Payment mismatch.")
    return {
        "reference": reference,
        "amount": str(amount),
        "payment": row["paymentReference"],
        "status": row["status"] if action == "sync" else "SUCCESS",
        "currency": "TZS",
    }
