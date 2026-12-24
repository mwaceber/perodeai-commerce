"""Require recent proof before entering any authenticated write handler."""

from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import SAFE_METHODS, BasePermission


class VerificationRequired(PermissionDenied):
    default_code = "verification_required"


class RecentFactor(BasePermission):
    def has_permission(self, request, view):
        actor = request.headers.get("Workspace-Actor")
        if actor is not None and actor != str(request.user.pk):
            raise PermissionDenied()
        if request.method in SAFE_METHODS or getattr(view, "allow_stale_factor", False):
            return True
        if not settings.AUTH_FACTOR_REQUIRED and not request.session.get(
            "factor_verified"
        ):
            return True
        verified = request.session.get("factor_verified_at")
        now = int(timezone.now().timestamp())
        if (
            type(verified) is not int
            or not 0 <= now - verified < settings.AUTH_FACTOR_FRESH_SECONDS
        ):
            raise VerificationRequired()
        return True
