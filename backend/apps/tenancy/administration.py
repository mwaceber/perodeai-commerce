from django.contrib.auth.hashers import check_password
from django.db import connection
from rest_framework.exceptions import NotFound

from apps.accounts.repository import scalar
from apps.accounts.security import (
    enforce_rate,
    request_uuid,
)
from apps.accounts.services import InvalidCredentials

from .context import tenant_transaction
from .onboarding import (
    actor_arguments,
    encode_payload,
    json_call,
    translate_database_errors,
)


def organization_settings(
    request,
    organization_id,
    changes=None,
):
    return json_call(
        """
        SELECT tenancy.customer_settings(
            %s, %s, %s, %s::JSONB, %s
        )::TEXT
        """,
        [
            *actor_arguments(request),
            organization_id,
            (encode_payload(changes) if changes is not None else None),
            request_uuid(request),
        ],
    )


def administrative_read(
    request,
    organization_id,
    resource,
    limit=50,
    offset=0,
):
    return json_call(
        """
        SELECT tenancy.customer_admin_read(
            %s, %s, %s, %s, %s, %s, %s
        )::TEXT
        """,
        [
            *actor_arguments(request),
            organization_id,
            resource,
            limit,
            offset,
            request_uuid(request),
        ],
    )


def update_membership(
    request,
    organization_id,
    principal_id,
    payload,
):
    with translate_database_errors():
        scalar(
            """
            SELECT tenancy.customer_manage_member(
                %s, %s, %s, %s, %s::JSONB, %s
            )
            """,
            [
                *actor_arguments(request),
                organization_id,
                principal_id,
                encode_payload(payload),
                request_uuid(request),
            ],
        )


def ownership_transfer(
    request,
    organization_id,
    *,
    action,
    password,
    target_id=None,
    transfer_id=None,
):
    enforce_rate(
        request._request,
        action="ownership-transfer",
        identifier=str(request.user.pk),
        ip_limit=30,
        identifier_limit=10,
    )

    if not check_password(
        password,
        request.user.password,
    ):
        raise InvalidCredentials()

    with translate_database_errors():
        result = scalar(
            """
            SELECT tenancy.customer_transfer_ownership(
                %s, %s, %s, %s, %s, %s, %s
            )
            """,
            [
                *actor_arguments(request),
                organization_id,
                action,
                target_id,
                transfer_id,
                request_uuid(request),
            ],
        )

    return {
        "transfer_id": result,
    }


def set_audit_request(cursor, request):
    request_id = request_uuid(request)

    cursor.execute(
        """
        SELECT set_config(
            'perodeai.audit_request',
            %s,
            TRUE
        )
        """,
        [str(request_id) if request_id else ""],
    )


def branch_payload(row):
    return {
        "id": row[0],
        "code": row[1],
        "name": row[2],
        "status": row[3],
        "created_at": row[4],
        "updated_at": row[5],
    }


def list_branches(
    request,
    organization_id,
    limit=50,
    offset=0,
):
    with tenant_transaction(
        principal_id=request.user.pk,
        organization_id=organization_id,
    ):
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    id,
                    code,
                    name,
                    status,
                    created_at,
                    updated_at

                FROM tenancy.branches

                WHERE organization_id = %s

                ORDER BY code, id

                LIMIT %s OFFSET %s
                """,
                [
                    organization_id,
                    limit,
                    offset,
                ],
            )

            return [branch_payload(row) for row in cursor.fetchall()]


def create_branch(
    request,
    organization_id,
    payload,
):
    with translate_database_errors():
        with tenant_transaction(
            principal_id=request.user.pk,
            organization_id=organization_id,
        ):
            with connection.cursor() as cursor:
                set_audit_request(cursor, request)

                cursor.execute(
                    """
                    INSERT INTO tenancy.branches (
                        organization_id,
                        code,
                        name
                    )
                    VALUES (%s, %s, %s)

                    RETURNING
                        id,
                        code,
                        name,
                        status,
                        created_at,
                        updated_at
                    """,
                    [
                        organization_id,
                        payload["code"],
                        payload["name"],
                    ],
                )

                return branch_payload(cursor.fetchone())


def update_branch(
    request,
    organization_id,
    branch_id,
    payload,
):
    with translate_database_errors():
        with tenant_transaction(
            principal_id=request.user.pk,
            organization_id=organization_id,
        ):
            with connection.cursor() as cursor:
                set_audit_request(cursor, request)

                cursor.execute(
                    """
                    UPDATE tenancy.branches

                    SET name = %s,
                        status = %s

                    WHERE organization_id = %s
                      AND id = %s

                    RETURNING
                        id,
                        code,
                        name,
                        status,
                        created_at,
                        updated_at
                    """,
                    [
                        payload["name"],
                        payload["status"],
                        organization_id,
                        branch_id,
                    ],
                )

                row = cursor.fetchone()

                if row is None:
                    raise NotFound("Branch unavailable.")

                return branch_payload(row)
