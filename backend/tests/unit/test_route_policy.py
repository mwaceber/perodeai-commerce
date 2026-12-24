"""Compare every registered API operation with the public boundary and v1 contract."""

import re
from pathlib import Path
from uuid import uuid4

import yaml
from django.conf import settings
from django.test import Client, override_settings
from django.urls import URLResolver, get_resolver
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import AllowAny, IsAuthenticated

from apps.accounts.permissions import RecentFactor

PUBLIC = {
    ("get", "health/live/"),
    ("get", "health/ready/"),
    ("get", "auth/csrf/"),
    ("post", "auth/login/"),
    ("post", "auth/factor/"),
    ("post", "auth/activate/"),
    ("post", "auth/password/reset/request/"),
    ("post", "auth/password/reset/confirm/"),
    ("post", "stores/{shop}/catalog/"),
    ("post", "stores/{shop}/order/"),
    ("post", "stores/{shop}/event/"),
    ("post", "stores/{shop}/track/"),
}


def api_routes(resolver, prefix=""):
    for entry in resolver.url_patterns:
        path = prefix + str(entry.pattern)
        if isinstance(entry, URLResolver):
            yield from api_routes(entry, path)
        elif path.startswith("api/v1/"):
            route = re.sub(r"<(?:\w+:)?(\w+)>", r"{\1}", path.removeprefix("api/v1/"))
            if settings.DEBUG and route in {"schema/", "docs/"}:
                continue
            view = entry.callback.cls
            for verb in view.http_method_names:
                if verb not in {"head", "options"} and hasattr(view, verb):
                    yield verb, route, view


@override_settings(ALLOWED_HOSTS=["testserver"])
def test_v1_operations_match_auth_and_csrf_policy():
    spec = Path(__file__).resolve().parents[2] / "openapi.yaml"
    paths = yaml.safe_load(spec.read_text(encoding="utf-8"))["paths"]
    expected = {
        (verb, path.removeprefix("/api/v1/")): detail
        for path, methods in paths.items()
        for verb, detail in methods.items()
    }
    seen = set()
    client = Client(enforce_csrf_checks=True)
    for verb, route, view in api_routes(get_resolver()):
        operation = (verb, route)
        assert operation not in seen, operation
        seen.add(operation)
        assert operation in expected, operation
        public = operation in PUBLIC
        assert expected[operation]["security"] == (
            [{}] if public else [{"cookieAuth": []}]
        ), operation
        if public:
            assert (
                view.permission_classes == [AllowAny]
                and not view.authentication_classes
            ), operation
        else:
            assert view.authentication_classes == [SessionAuthentication], operation
            assert view.permission_classes == [IsAuthenticated, RecentFactor], operation
            assert bool(getattr(view, "allow_stale_factor", False)) == (
                route in {"auth/logout/", "auth/step-up/"}
            ), operation
        if not public or verb != "get":
            url = "/api/v1/" + re.sub(r"{\w+}", lambda _: str(uuid4()), route)
            response = client.generic(
                verb.upper(), url, data="{}", content_type="application/json"
            )
            assert response.status_code == 403, operation
    assert seen == set(expected)
    assert PUBLIC <= seen
