from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.utils import timezone


class SessionIdleMiddleware:
    """Only staff API activity extends idle time, never the absolute deadline."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info
        staff_route = (
            path.startswith("/api/v1/")
            and not path.startswith("/api/v1/stores/")
            and path != "/api/v1/auth/csrf/"
        )
        if staff_route and SESSION_KEY in request.session:
            now = int(timezone.now().timestamp())
            last_seen = request.session.get("last_staff_activity")
            if (
                type(last_seen) is not int
                or (
                    settings.AUTH_FACTOR_REQUIRED
                    and request.session.get("factor_verified") is not True
                )
                or not 0 <= now - last_seen < settings.AUTH_SESSION_IDLE_SECONDS
            ):
                request.session.flush()
            elif now - last_seen >= 60:
                # Avoid a DB write on every request. Login sets a fixed UTC expiry.
                request.session["last_staff_activity"] = now
        response = self.get_response(request)
        if staff_route and SESSION_KEY in request.session:
            now = timezone.now()
            idle = (
                request.session.get("last_staff_activity", 0)
                + settings.AUTH_SESSION_IDLE_SECONDS
            )
            remaining = min(
                idle - now.timestamp(), request.session.get_expiry_age(modification=now)
            )
            response["X-Session-Remaining"] = str(max(0, int(remaining)))
        return response
