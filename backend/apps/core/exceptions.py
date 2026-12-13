import logging

from django.http import JsonResponse
from rest_framework.exceptions import (
    PermissionDenied,
    ValidationError,
)
from rest_framework.response import Response
from rest_framework.views import exception_handler

from apps.tenancy.context import TenantAccessDenied

logger = logging.getLogger("perodeai.exceptions")


ERROR_MESSAGES = {
    400: "The request is invalid.",
    401: "Authentication is required.",
    403: "Access denied.",
    404: "The requested resource was not found.",
    405: "The request method is not allowed.",
    429: "Too many requests.",
    500: "An unexpected server error occurred.",
    503: "The service is temporarily unavailable.",
    409: "The request conflicts with existing state.",
}


def error_payload(
    *,
    status_code,
    request_id,
    code=None,
    details=None,
):
    payload = {
        "error": {
            "code": code or f"http_{status_code}",
            "message": ERROR_MESSAGES.get(
                status_code,
                "The request could not be completed.",
            ),
            "request_id": request_id,
        },
    }

    if details is not None:
        payload["error"]["details"] = details

    return payload


def api_exception_handler(exc, context):
    request = context.get("request")

    request_id = getattr(
        request,
        "request_id",
        None,
    )

    if isinstance(exc, TenantAccessDenied):
        exc = PermissionDenied(detail="Organization access denied.")

    response = exception_handler(exc, context)

    if response is None:
        logger.error(
            "api.unhandled_exception",
            exc_info=(
                type(exc),
                exc,
                exc.__traceback__,
            ),
        )

        return Response(
            error_payload(
                status_code=500,
                request_id=request_id,
                code="internal_error",
            ),
            status=500,
        )

    details = response.data if isinstance(exc, ValidationError) else None

    response.data = error_payload(
        status_code=response.status_code,
        request_id=request_id,
        code=getattr(exc, "default_code", None),
        details=details,
    )

    return response


def bad_request(request, exception):
    return JsonResponse(
        error_payload(
            status_code=400,
            request_id=getattr(request, "request_id", None),
        ),
        status=400,
    )


def permission_denied(request, exception):
    return JsonResponse(
        error_payload(
            status_code=403,
            request_id=getattr(request, "request_id", None),
        ),
        status=403,
    )


def not_found(request, exception):
    return JsonResponse(
        error_payload(
            status_code=404,
            request_id=getattr(request, "request_id", None),
        ),
        status=404,
    )


def server_error(request):
    return JsonResponse(
        error_payload(
            status_code=500,
            request_id=getattr(request, "request_id", None),
            code="internal_error",
        ),
        status=500,
    )


def csrf_failure(request, reason=""):
    response = JsonResponse(
        error_payload(
            status_code=403,
            request_id=getattr(
                request,
                "request_id",
                None,
            ),
            code="csrf_failed",
        ),
        status=403,
    )

    response["Cache-Control"] = "no-store"

    return response
