"""Password-bound authentication challenges. No session authority until proof."""

import logging
import secrets
from uuid import UUID

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone
from pyotp.exceptions import OTPVerificationError
from rest_framework.exceptions import APIException, PermissionDenied

from . import repository
from .security import enforce_rate, request_uuid, token_digest

logger = logging.getLogger("perodeai.auth")
TTL = 300


class FactorUnavailable(APIException):
    status_code = 503
    default_detail = "Account verification is temporarily unavailable."


def cipher():
    if not settings.AUTH_FACTOR_KEY:
        raise FactorUnavailable()
    return Fernet(settings.AUTH_FACTOR_KEY)


def state(user):
    return repository.scalar(
        "SELECT identity.factor_state(%s,%s)", [user.pk, user.session_version]
    )


def notify(user, message, *, required=False):
    try:
        sent = send_mail(
            "PerodeAI Commerce account security",
            message + "\nIf this was not you, contact your administrator immediately.",
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
        )
        if sent != 1:
            raise RuntimeError()
    except Exception:
        logger.error("auth.factor.notification_failed")
        if required:
            raise FactorUnavailable() from None


def begin(request, user, *, replacing=False):
    enrolled = state(user) is not None
    if not enrolled and not settings.AUTH_FACTOR_REQUIRED and not replacing:
        return None
    request.session.flush()
    pending = {
        "actor": str(user.pk),
        "version": str(user.session_version),
        "expires": int(timezone.now().timestamp()) + TTL,
        "replacing": replacing,
    }
    result = {"challenge": "verify"}
    if replacing or not enrolled:
        enforce_rate(
            request,
            action="factor-setup",
            identifier=str(user.pk),
            ip_limit=20,
            identifier_limit=4,
        )
        key = pyotp.random_base32()
        email_code = secrets.token_hex(8)
        pending["seed"] = cipher().encrypt(key.encode()).decode()
        pending["mail"] = token_digest(email_code)
        notify(
            user,
            "Confirm authenticator setup within five minutes. "
            "Never share this code.\n\n" + email_code,
            required=True,
        )
        result = {"challenge": "enroll", "setup_key": key}
    request.session["factor"] = pending
    request.session.set_expiry(TTL)
    return result


def deny(request, actor=None):
    repository.record_event("login.failed", actor, request_uuid(request))
    raise PermissionDenied("Verification failed.")


def verification_limit(request, actor):
    enforce_rate(
        request,
        action="factor-verify",
        identifier=str(actor),
        ip_limit=40,
        identifier_limit=8,
        window_seconds=900,
    )


def authenticator_step(request, actor, encrypted, code):
    try:
        secret = cipher().decrypt(encrypted.encode()).decode()
        return pyotp.TOTP(secret).verify_and_get_timecode(code, valid_window=1)
    except OTPVerificationError:
        deny(request, actor)
    except InvalidToken:
        raise FactorUnavailable() from None


def step_up(request, code):
    user = request.user
    verification_limit(request, user.pk)
    seed = state(user)
    if not seed or request.session.get("factor_verified") is not True:
        deny(request, user.pk)
    step = authenticator_step(request, user.pk, seed, code)
    # Share the atomic counter with sign-in so neither flow can replay the other.
    version = repository.scalar(
        "SELECT identity.factor_commit(%s,%s,%s,%s,NULL,NULL,NULL,false)",
        [user.pk, user.session_version, request_uuid(request), step],
    )
    if version is None:
        deny(request, user.pk)
    request.session.cycle_key()
    request.session["factor_verified_at"] = int(timezone.now().timestamp())


def verify(request, code, email_code="", replace=False):
    pending = request.session.get("factor")
    if not pending or pending["expires"] <= int(timezone.now().timestamp()):
        request.session.flush()
        raise PermissionDenied("Sign in again.")
    actor = UUID(pending["actor"])
    verification_limit(request, actor)
    user = repository.lookup_account(principal_id=actor)
    if user is None or str(user.session_version) != pending["version"]:
        request.session.flush()
        deny(request, actor)
    seed = pending.get("seed")
    current = state(user)
    if seed and (
        replace
        or not secrets.compare_digest(token_digest(email_code), pending["mail"])
        or (current is not None) != pending["replacing"]
    ):
        deny(request, actor)
    step = recovery = hashes = None
    codes = []
    if not seed and current and len(code) == 32:
        recovery = token_digest(code)
    else:
        if not (seed or current) or len(code) != 6 or not code.isdecimal():
            deny(request, actor)
        step = authenticator_step(request, actor, seed or current, code)
    if seed:
        codes = [secrets.token_hex(16) for _ in range(10)]
        hashes = [token_digest(item) for item in codes]
    version = repository.scalar(
        "SELECT identity.factor_commit(%s,%s,%s,%s,%s,%s,%s,%s)",
        [
            actor,
            user.session_version,
            request_uuid(request),
            step,
            recovery,
            seed,
            hashes,
            pending["replacing"],
        ],
    )
    if version is None:
        deny(request, actor)
    user.session_version = version
    if seed:
        notify(
            user, "Your authenticator and single-use recovery codes have been updated."
        )
    if recovery:
        notify(user, "A recovery code was used. Other sessions have been revoked.")
    if replace:
        return None, begin(request, user, replacing=True)
    return user, {"recovery_codes": codes} if codes else {}
