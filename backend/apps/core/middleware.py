import logging
from time import perf_counter
from uuid import uuid4

from .logging import request_id_context

logger = logging.getLogger("perodeai.http")


class RequestContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request_id = uuid4().hex

        request.request_id = request_id

        token = request_id_context.set(request_id)

        started_at = perf_counter()

        try:
            response = self.get_response(request)

            duration_ms = round(
                (perf_counter() - started_at) * 1000,
                2,
            )

            response["X-Request-ID"] = request_id
            response["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
            if request.path.startswith("/api/"):
                response["Cache-Control"] = "no-store"
                response["Cross-Origin-Resource-Policy"] = "same-origin"

            logger.info(
                "http.request.completed",
                extra={
                    "http_method": request.method,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                },
            )

            return response

        finally:
            request_id_context.reset(token)
