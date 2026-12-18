from apps.accounts.security import request_uuid
from apps.integrity.transactions import execute_command
from apps.tenancy.onboarding import actor_arguments, encode_payload, json_call


def accounting_command(request, organization_id, key, action, payload):
    correlation_id = request_uuid(request)
    return execute_command(
        domain="accounting",
        action=action,
        request_id=correlation_id,
        statement="""
            SELECT commerce_finance.customer_command(
                %s, %s, %s, %s, %s, %s::JSONB, %s
            )::TEXT
        """,
        parameters=[
            *actor_arguments(request),
            organization_id,
            key,
            action,
            encode_payload(payload),
            correlation_id,
        ],
    )


def read_accounting(request, organization_id, resource, *, limit, offset):
    return json_call(
        """
        SELECT commerce_finance.customer_read(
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
