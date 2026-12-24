import logging
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import (
    authenticate,
    login,
    logout,
)
from django.contrib.auth.hashers import (
    check_password,
    make_password,
)
from django.core.mail import send_mail
from django.middleware.csrf import rotate_token
from django.utils import timezone
from rest_framework.exceptions import (
    PermissionDenied,
    ValidationError,
)

from . import factors, repository
from .security import (
    enforce_rate,
    generate_token,
    normalize_email,
    request_uuid,
    token_digest,
    validated_password_hash,
)

logger = logging.getLogger("perodeai.auth")


class InvalidCredentials(PermissionDenied):
    default_code = "invalid_credentials"


def deliver_auth_token(email, purpose, token):
    if purpose == "activation":
        subject = "Activate your PerodeAI Commerce account"
        lifetime = "24 hours"

    elif purpose == "reset":
        subject = "PerodeAI Commerce password recovery"
        lifetime = "30 minutes"

    else:
        raise ValueError("Unsupported token purpose.")

    message = (
        "PerodeAI Commerce\n\n"
        f"Your {purpose} token is:\n\n"
        f"{token}\n\n"
        f"This token expires in {lifetime}.\n"
        "Do not share this token with anyone.\n"
        "If you did not expect this message, ignore it."
    )

    result = send_mail(
        subject=subject,
        message=message,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[email],
        fail_silently=False,
    )

    if result != 1:
        raise RuntimeError("Authentication email was not accepted.")


def invite_account(email, principal_id=None):
    email = normalize_email(email)

    token = generate_token()

    account_id = repository.invite(
        email,
        principal_id,
        make_password(None),
        token_digest(token),
    )

    deliver_auth_token(
        email,
        "activation",
        token,
    )

    return account_id


def login_account(request, email, password):
    email = normalize_email(email)

    enforce_rate(
        request,
        action="login",
        identifier=email,
        ip_limit=30,
        identifier_limit=10,
    )

    user = authenticate(
        request=request,
        email=email,
        password=password,
    )

    correlation_id = request_uuid(request)

    if user is None:
        repository.record_event(
            "login.failed",
            None,
            correlation_id,
        )

        raise InvalidCredentials()

    challenge = factors.begin(request, user)
    if challenge:
        return None, challenge
    return establish_session(request, user), {}


def establish_session(request, user, *, verified=False):
    if not repository.record_login(
        user,
        request_uuid(request),
    ):
        raise InvalidCredentials()

    # Always rotate the browser session on login.

    request.session.flush()

    login(request, user, backend=settings.AUTHENTICATION_BACKENDS[0])
    request.session["factor_verified"] = verified
    if verified:
        request.session["factor_verified_at"] = int(timezone.now().timestamp())
    request.session["last_staff_activity"] = int(timezone.now().timestamp())

    request.session.set_expiry(
        timezone.now() + timedelta(seconds=settings.AUTH_SESSION_LIFETIME_SECONDS)
    )

    return user


def logout_account(request):
    principal_id = request.user.pk if request.user.is_authenticated else None

    logout(request)

    rotate_token(request)

    repository.record_event(
        "logout",
        principal_id,
        request_uuid(request),
    )


def request_password_reset(request, email):
    email = normalize_email(email)

    enforce_rate(
        request,
        action="reset-request",
        identifier=email,
        ip_limit=20,
        identifier_limit=3,
        window_seconds=3600,
    )

    token = generate_token()

    issued = repository.issue_reset(
        email,
        token_digest(token),
        request_uuid(request),
    )

    if issued:
        try:
            deliver_auth_token(
                email,
                "reset",
                token,
            )

        except Exception:
            # Never disclose mail-delivery failure or
            # account existence through the public API.

            logger.exception("auth.recovery.delivery_failed")


def complete_credential_token(
    request,
    *,
    token,
    password,
    purpose,
):
    enforce_rate(
        request,
        action=f"complete-{purpose}",
        ip_limit=20,
    )

    digest = token_digest(token)

    email = repository.token_email(
        digest,
        purpose,
    )

    if email is None:
        raise ValidationError({"token": ["Invalid or expired token."]})

    password_hash = validated_password_hash(
        password,
        email,
    )

    completed = repository.complete_token(
        digest,
        purpose,
        password_hash,
        request_uuid(request),
    )

    if not completed:
        raise ValidationError({"token": ["Invalid or expired token."]})


def change_account_password(
    request,
    *,
    current_password,
    new_password,
):
    user = request.user

    enforce_rate(
        request,
        action="password-change",
        identifier=str(user.pk),
        ip_limit=30,
        identifier_limit=10,
    )

    if not check_password(
        current_password,
        user.password,
    ):
        raise InvalidCredentials()

    if current_password == new_password:
        raise ValidationError({"password": ["Choose a different password."]})

    new_hash = validated_password_hash(
        new_password,
        user.email,
    )

    changed = repository.change_password(
        user,
        new_hash,
        request_uuid(request),
    )

    if not changed:
        raise PermissionDenied("Credential state changed.")

    logout(request)

    rotate_token(request)
