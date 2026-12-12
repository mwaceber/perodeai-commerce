from uuid import UUID

from django.test import Client
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from apps.core.exceptions import api_exception_handler


def test_liveness_endpoint():
    client = Client()

    response = client.get("/api/v1/health/live/")

    assert response.status_code == 200

    assert response.json() == {
        "status": "ok",
    }

    assert response["Cache-Control"] == "no-store"


def test_request_correlation_identifier():
    client = Client()

    response = client.get("/api/v1/health/live/")

    request_id = response["X-Request-ID"]

    assert UUID(hex=request_id).version == 4


def test_request_identifiers_are_unique():
    client = Client()

    first = client.get("/api/v1/health/live/")

    second = client.get("/api/v1/health/live/")

    assert first["X-Request-ID"] != second["X-Request-ID"]


def test_readiness_failure(monkeypatch):
    monkeypatch.setattr(
        "apps.health.views.database_is_ready",
        lambda: False,
    )

    response = Client().get("/api/v1/health/ready/")

    assert response.status_code == 503

    assert response.json() == {
        "status": "unavailable",
    }


def test_readiness_success(monkeypatch):
    monkeypatch.setattr(
        "apps.health.views.database_is_ready",
        lambda: True,
    )

    response = Client().get("/api/v1/health/ready/")

    assert response.status_code == 200

    assert response.json() == {
        "status": "ok",
    }


def test_unsupported_api_version():
    response = Client().get("/api/v2/health/live/")

    assert response.status_code == 404


def test_default_endpoint_requires_authentication():
    class ProtectedView(APIView):
        def get(self, request):
            raise AssertionError("Unauthenticated request reached protected view.")

    request = APIRequestFactory().get("/")

    response = ProtectedView.as_view()(request)

    assert response.status_code in (401, 403)


def test_validation_error_contract():
    response = api_exception_handler(
        ValidationError({"quantity": ["This field is required."]}),
        {},
    )

    assert response.status_code == 400

    assert response.data["error"]["code"] == "invalid"

    assert "quantity" in (response.data["error"]["details"])


def test_internal_exception_does_not_expose_details():
    class FailingView(APIView):
        permission_classes = [AllowAny]

        def get(self, request):
            raise RuntimeError("sensitive-internal-information")

    request = APIRequestFactory().get("/")

    response = FailingView.as_view()(request)

    assert response.status_code == 500

    assert response.data["error"]["code"] == "internal_error"

    assert "sensitive-internal-information" not in str(response.data)
