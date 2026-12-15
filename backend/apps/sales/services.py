from apps.accounts.security import request_uuid
from apps.integrity.transactions import execute_command
from apps.tenancy.onboarding import (
    actor_arguments,
    encode_payload,
    json_call,
)


def sales_command(
    request,
    organization_id,
    idempotency_key,
    action,
    payload,
):
    correlation_id = request_uuid(request)

    parameters = [
        *actor_arguments(request),
        organization_id,
        idempotency_key,
        action,
        encode_payload(payload),
        correlation_id,
    ]

    return execute_command(
        domain="sales",
        action=action,
        request_id=correlation_id,
        statement="""
            SELECT commerce_sales.customer_command(
                %s, %s, %s, %s,
                %s, %s::JSONB, %s
            )::TEXT
        """,
        parameters=parameters,
    )


def read_sales(
    request,
    organization_id,
    resource,
    *,
    sale_id=None,
    warehouse_id=None,
    limit=50,
    offset=0,
):
    return json_call(
        """
        SELECT commerce_sales.customer_read(
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s
        )::TEXT
        """,
        [
            *actor_arguments(request),
            organization_id,
            resource,
            sale_id,
            warehouse_id,
            limit,
            offset,
            request_uuid(request),
        ],
    )
