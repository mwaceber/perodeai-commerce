BEGIN;

SET LOCAL ROLE perodeai_tenant_operator;

-- Existing Day 004 Alpha principal.

SELECT identity.invite_account(
    'alpha@example.invalid',

    '10000000-0000-4000-8000-000000000011',

    '!ci-unusable-password',

    encode(
        sha256(
            convert_to(repeat('A', 43), 'UTF8')
        ),
        'hex'
    )
);


-- Existing Day 004 Beta principal.

SELECT identity.invite_account(
    'beta@example.invalid',

    '10000000-0000-4000-8000-000000000012',

    '!ci-unusable-password',

    encode(
        sha256(
            convert_to(repeat('B', 43), 'UTF8')
        ),
        'hex'
    )
);


-- Expired activation test account.

SELECT identity.invite_account(
    'expired@example.invalid',

    NULL,

    '!ci-unusable-password',

    encode(
        sha256(
            convert_to(repeat('C', 43), 'UTF8')
        ),
        'hex'
    )
);


-- Replacement invitation test account.

SELECT identity.invite_account(
    'replacement@example.invalid',

    NULL,

    '!ci-unusable-password',

    encode(
        sha256(
            convert_to(repeat('D', 43), 'UTF8')
        ),
        'hex'
    )
);

SELECT identity.invite_account(
    'replacement@example.invalid',

    NULL,

    '!ci-unusable-password',

    encode(
        sha256(
            convert_to(repeat('E', 43), 'UTF8')
        ),
        'hex'
    )
);

RESET ROLE;


-- Deliberately expire the third fixture token.
-- This mutation is exclusively for disposable testing.

UPDATE identity.auth_tokens

SET created_at = NOW() - INTERVAL '2 days',

    expires_at = NOW() - INTERVAL '1 day'

WHERE token_digest = encode(
    sha256(
        convert_to(repeat('C', 43), 'UTF8')
    ),
    'hex'
);

COMMIT;
