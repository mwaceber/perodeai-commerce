import json
import logging
from contextlib import contextmanager

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.mail import send_mail
from django.core.serializers.json import DjangoJSONEncoder
from django.db import DatabaseError
from rest_framework.exceptions import (
    APIException,
    PermissionDenied,
    ValidationError,
)

from apps.accounts.repository import scalar
from apps.accounts.security import (
    enforce_rate,
    generate_token,
    request_uuid,
    token_digest,
)
from apps.accounts.services import deliver_auth_token

logger = logging.getLogger("perodeai.onboarding")


class BusinessConflict(APIException):
    status_code = 409
    default_code = "business_conflict"
    default_detail = "The requested operation conflicts with existing state."


class BusinessTemporarilyUnavailable(APIException):
    status_code = 503
    default_code = "business_temporarily_unavailable"
    default_detail = "Retry the operation shortly."


@contextmanager
def translate_database_errors():
    try:
        yield

    except DatabaseError as exc:
        sqlstate = getattr(
            exc.__cause__,
            "sqlstate",
            None,
        )

        if sqlstate == "42501":
            raise PermissionDenied("Organizational access denied.") from exc

        if sqlstate == "23505":
            raise BusinessConflict() from exc

        if sqlstate in {
            "22023",
            "22P02",
            "23502",
            "23503",
            "23514",
            "22003",
            "22001",
        }:
            raise ValidationError("Invalid business configuration.") from exc

        if sqlstate in {
            "40001",
            "40P01",
            "55P03",
        }:
            raise BusinessTemporarilyUnavailable() from exc

        raise


def encode_payload(payload):
    return json.dumps(
        payload,
        cls=DjangoJSONEncoder,
        separators=(",", ":"),
    )


def json_call(sql, parameters):
    with translate_database_errors():
        result = scalar(sql, parameters)

    return json.loads(result) if isinstance(result, str) else result


def actor_arguments(request):
    return [
        request.user.pk,
        request.user.session_version,
    ]


def onboard_business(request, idempotency_key, payload):
    enforce_rate(
        request._request,
        action="business-onboarding",
        identifier=str(request.user.pk),
        ip_limit=100,
        identifier_limit=30,
        window_seconds=3600,
    )

    return json_call(
        """
        SELECT tenancy.customer_onboard(
            %s, %s, %s, %s::JSONB, %s
        )::TEXT
        """,
        [
            *actor_arguments(request),
            idempotency_key,
            encode_payload(payload),
            request_uuid(request),
        ],
    )


def deliver_employee_invitation(email, token):
    result = send_mail(
        subject="PerodeAI Commerce organization invitation",
        message=(
            "You have been invited to join an organization "
            "on PerodeAI Commerce.\n\n"
            f"Your membership invitation token is:\n\n{token}\n\n"
            "Sign in with the invited email address before "
            "accepting this invitation.\n"
            "The invitation expires in 72 hours.\n"
            "Do not share this token."
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[email],
        fail_silently=False,
    )

    if result != 1:
        raise RuntimeError("Invitation email was not accepted.")


def prepare_invitation(request):
    enforce_rate(
        request._request,
        action="employee-invitation",
        identifier=str(request.user.pk),
        ip_limit=100,
        identifier_limit=30,
        window_seconds=3600,
    )

    membership_token = generate_token()
    activation_token = generate_token()

    return membership_token, activation_token


def invitation_credentials(tokens):
    membership_token, activation_token = tokens
    return {
        "membership": token_digest(membership_token),
        "activation": token_digest(activation_token),
        "password": make_password(None),
    }


def invite_employee(request, organization_id, payload):
    tokens = prepare_invitation(request)
    credentials = invitation_credentials(tokens)
    result = json_call(
        """
        SELECT tenancy.customer_invite(
            %s, %s, %s, %s::JSONB,
            %s, %s, %s, %s
        )::TEXT
        """,
        [
            *actor_arguments(request),
            organization_id,
            encode_payload(payload),
            credentials["membership"],
            credentials["activation"],
            credentials["password"],
            request_uuid(request),
        ],
    )

    return send_invitation(payload["email"], tokens, result)


def send_invitation(email, tokens, result):
    # Only the transaction which created the invitation sends after commit.
    membership_token, activation_token = tokens

    if result["activation_required"]:
        try:
            deliver_auth_token(
                email,
                "activation",
                activation_token,
            )
        except Exception:
            logger.exception("employee.activation.delivery_failed")

    try:
        deliver_employee_invitation(
            email,
            membership_token,
        )
    except Exception:
        logger.exception("employee.invitation.delivery_failed")

    # Do not disclose whether the recipient already
    # possessed a PerodeAI account.

    return {
        "invitation_id": result["invitation_id"],
        "status": "pending",
    }


def preview_employee_invitation(request, token):
    enforce_rate(
        request._request,
        action="employee-invitation-preview",
        identifier=str(request.user.pk),
        ip_limit=100,
        identifier_limit=20,
    )
    return json_call(
        "SELECT tenancy.invitation_preview(%s,%s,%s,%s)::text",
        [*actor_arguments(request), token_digest(token), request_uuid(request)],
    )


def accept_employee_invitation(request, token):
    enforce_rate(
        request._request,
        action="employee-invitation-acceptance",
        identifier=str(request.user.pk),
        ip_limit=100,
        identifier_limit=20,
    )

    with translate_database_errors():
        organization_id = scalar(
            """
            SELECT tenancy.customer_accept_invitation(
                %s, %s, %s, %s
            )
            """,
            [
                *actor_arguments(request),
                token_digest(token),
                request_uuid(request),
            ],
        )

    return {
        "organization_id": organization_id,
    }


def cancel_employee_invitation(
    request,
    organization_id,
    invitation_id,
):
    with translate_database_errors():
        scalar(
            """
            SELECT tenancy.customer_cancel_invitation(
                %s, %s, %s, %s, %s
            )
            """,
            [
                *actor_arguments(request),
                organization_id,
                invitation_id,
                request_uuid(request),
            ],
        )
