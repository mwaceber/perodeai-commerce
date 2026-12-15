from apps.accounts.repository import scalar
from apps.accounts.security import request_uuid
from apps.integrity.transactions import execute_command
from apps.tenancy.onboarding import (
    actor_arguments,
    encode_payload,
    json_call,
    translate_database_errors,
)


def inventory_command(
    request,
    organization_id,
    idempotency_key,
    action,
    payload,
):
    correlation_id = request_uuid(request)

    if action == "correction.reverse":
        return execute_command(
            domain="inventory",
            action=action,
            request_id=correlation_id,
            statement="""
                SELECT commerce_inventory.reverse_operation(
                    %s, %s, %s, %s, %s, %s, %s
                )::TEXT
            """,
            parameters=[
                *actor_arguments(request),
                organization_id,
                idempotency_key,
                payload["original_operation_id"],
                payload["reason"],
                correlation_id,
            ],
        )

    parameters = [
        *actor_arguments(request),
        organization_id,
        idempotency_key,
        action,
        encode_payload(payload),
        correlation_id,
    ]

    return execute_command(
        domain="inventory",
        action=action,
        request_id=correlation_id,
        statement="""
            SELECT commerce_inventory.customer_command(
                %s, %s, %s, %s,
                %s, %s::JSONB, %s
            )::TEXT
        """,
        parameters=parameters,
    )


def read_inventory(
    request,
    organization_id,
    resource,
    *,
    warehouse_id=None,
    limit=50,
    offset=0,
):
    return json_call(
        """
        SELECT commerce_inventory.customer_read(
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s,
            %s
        )::TEXT
        """,
        [
            *actor_arguments(request),
            organization_id,
            resource,
            warehouse_id,
            limit,
            offset,
            request_uuid(request),
        ],
    )


def expire_due_reservations(
    request,
    organization_id,
    limit,
):
    with translate_database_errors():
        count = scalar(
            """
            SELECT commerce_inventory.expire_due(
                %s, %s, %s, %s, %s
            )
            """,
            [
                *actor_arguments(request),
                organization_id,
                limit,
                request_uuid(request),
            ],
        )

    return {"expired_count": count}
