"""Exercise the HTTP adapter with scripted responses and no external connection."""

from collections import deque
from types import SimpleNamespace
from uuid import uuid4

import pytest
from rest_framework.exceptions import ValidationError

from apps.portal import billpay

TOKEN = (200, b'{"token":"Bearer fixture"}')
ORDER = {"amount": "1.00", "reference": "TEST"}
EXISTING = b'{"billPayNumber":"TEST","billAmount":1.00,"billPaymentMode":"EXACT","billDescription":"Order TEST"}'
PAYMENT = b'{"orderReference":"TEST","clientId":"fixture","paymentReference":"P","status":"SUCCESS","collectedAmount":1,"collectedCurrency":"TZS"}'


@pytest.fixture
def transport(monkeypatch):
    org = uuid4()
    replies = deque([TOKEN])
    calls = []
    closed = []

    class LocalConnection:
        def __init__(self, host, timeout):
            assert host == "api.clickpesa.com" and timeout == 5

        def request(self, method, path, body, headers):
            calls.append((method, path))

        def getresponse(self):
            status, raw = replies.popleft()
            return SimpleNamespace(status=status, read=lambda limit: raw[:limit])

        def close(self):
            closed.append(self)

    monkeypatch.setattr(billpay, "HTTPSConnection", LocalConnection)
    monkeypatch.setenv("DJANGO_SETTINGS_MODULE", "config.settings.production")
    monkeypatch.setenv("DEPLOYMENT_ENV", "production")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("CLICKPESA_ENABLED", "1")
    monkeypatch.setenv("CLICKPESA_ORGANIZATION", str(org))
    monkeypatch.setenv("CLICKPESA_CLIENT_ID", "fixture")
    monkeypatch.setenv("CLICKPESA_API_KEY", uuid4().hex)
    yield org, replies, calls
    assert len(closed) == len(calls)
    assert not replies


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (200, b"null"),
        (200, b"{}"),
        (200, b'{"billAmount":0,"billAmount":1}'),
        (200, EXISTING.replace(b"1.00", b"true")),
        (200, EXISTING.replace(b"1.00", b"NaN")),
        (200, EXISTING.replace(b"1.00", b"Infinity")),
        (200, EXISTING.replace(b"1.00", b"1e9999999999999999999999999")),
        (200, EXISTING + b" " * 65536),
        (200, b"[" * 5000 + b"]" * 5000),
        (200, b'{"unclosed":'),
        (302, b""),
        (503, b""),
    ],
)
def test_uncertain_lookup_never_starts_bill_creation(transport, status, body):
    org, replies, calls = transport
    replies.append((status, body))
    with pytest.raises(billpay.CommercialUnavailable):
        billpay.evidence(org, "bill", ORDER, {})
    assert calls == [
        ("POST", "/third-parties/generate-token"),
        ("GET", "/third-parties/billpay/TEST"),
    ]


def test_missing_bill_requires_creation_and_independent_readback(transport):
    org, replies, calls = transport
    replies.extend([(404, b""), (201, b'{"billPayNumber":"TEST"}'), (200, EXISTING)])
    assert billpay.evidence(org, "bill", ORDER, {}) == {"reference": "TEST"}
    assert calls[2:] == [
        ("POST", "/third-parties/billpay/create-order-control-number"),
        ("GET", "/third-parties/billpay/TEST"),
    ]


@pytest.mark.parametrize(
    "row",
    [
        PAYMENT.replace(b'"collectedAmount":1', b'"collectedAmount":true'),
        PAYMENT + b',{"status":"PENDING"}',
        PAYMENT + b",null",
        PAYMENT + b"," + PAYMENT.replace(b"SUCCESS", b"REVERSED"),
    ],
)
def test_ambiguous_collection_never_authorizes_payment(transport, row):
    org, replies, _ = transport
    replies.append((200, b"[" + row + b"]"))
    with pytest.raises(ValidationError):
        billpay.evidence(org, "collect", ORDER, {"payment": "P"})


def test_repeated_payment_fields_cannot_overwrite_reversal(transport):
    org, replies, _ = transport
    duplicate = PAYMENT.replace(b'"status":', b'"status":"REVERSED","status":')
    replies.append((200, b"[" + duplicate + b"]"))
    with pytest.raises(billpay.CommercialUnavailable):
        billpay.evidence(org, "collect", ORDER, {"payment": "P"})
