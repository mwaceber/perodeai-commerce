# Authenticator rollout

## Prepare

Production Django settings require MFA for **every staff account**, including owners and administrators. A storefront guest has no staff account. Use the same settings in isolated staging with live collections disabled, a test mail sink and a separate factor key. Development supports password-only synthetic accounts until enrollment. Registered factors remain required. Never expose a development server.

Provision DJANGO_FACTOR_KEY through a secret manager. Use an independently generated Fernet key, separate from DJANGO_SECRET_KEY, with the same value across the environment's app workers. Never put it in source, browser code, screenshots, traces or chat. Back it up separately from the database, restrict retrieval, test independent recovery and validate worker clock synchronization. A changed key alone cannot decrypt existing factors. Rehearse an authorized re-encryption migration before rotating a live key. See [Fernet key handling](https://cryptography.io/en/latest/fernet/) and [PyOTP verification](https://pyauth.github.io/pyotp/).

Run the accounts.0005_authenticator migration before serving the new code. Apply with the migration role after worker role provisioning. Ensure the old application has been drained before enrollment. Flush or revoke legacy access and verify that a password-only session cannot read the API. Older login clients must handle HTTP 202 and complete the challenge before expecting a session. Do not roll back to code that ignores registered factors. This migration intentionally has no reverse operation. Preserve factors, versions and audit records during forward recovery.

## Use

1. Enter the account password. A challenge lasts five minutes. No authorized API session exists at this point.
2. At first use, manually add the setup key to a time-based authenticator. Enter the setup code from email and the current six-digit app code. Do not share them. Store the ten single-use recovery codes securely, separate from the authenticator. They are shown once.
3. For ordinary login enter the current app code. A code accepted once cannot authorize a second login in the same time interval. Wait for a new code. The limit is eight verification attempts per account and forty per IP in a 15-minute window.
4. For a lost device, sign in with the password and an unused recovery code. Choose replacement before submitting to set up a new authenticator. Current authenticator users can likewise replace the factor at sign-in. Replacement also requires email confirmation and proof from the new app. Old recovery codes cease to work after replacement.
5. Recovery, enrollment and replacement rotate the account session version, invalidate outstanding password tokens and trigger security email. Password reset alone leaves the factor in place. If setup or delivery fails, start a fresh sign-in. If all factors are inaccessible, escalate for verified recovery. There is no self-service bypass. Do not delete database rows to unlock an account.

## Verify and monitor

Test with synthetic accounts and an in-memory or isolated test mailbox. Check for denied API reads during enrollment, wrong or expired codes, repeated and concurrent use, a disabled account, changed password, replaced device, revoked prior sessions, notification delivery and audit events. Inspect aggregate counts only. Alert on auth.factor.notification_failed and investigate unexpected replacement. Gate public rollout on independent review and the recovery drill.

## Reconfirming protected requests

After 15 minutes since the last successful factor verification, authenticated non-safe methods require another authenticator code. This includes POST-based searches and commands. Logout and the verification endpoint remain available. Public routes retain their original access rules. The 15-minute window is an engineering default for review in the supervised pilot.

A 403 with error code `verification_required` means the handler has not run. Send a current six-digit app code to `POST /api/v1/auth/step-up/` with session and CSRF protection. The endpoint shares the sign-in attempt budget and replay counter. A recovery code is for sign-in only. Success returns 204 and rotates the session key without moving the absolute deadline. Obtain a new CSRF token and retry the original unchanged command once with its existing idempotency key. The workspace does this after the operator confirms. A generic 403 requires access review. A timeout on the business command requires the normal recovery check.

The workspace uses the shorter of idle and absolute time remaining reported by the server. It clears enrollment keys and the recovery list after five minutes. Clearing one screen cannot invalidate a copied code. Keep the device private until the codes are stored.

## Upgrading password storage

Apply accounts.0006_hash_upgrade before serving the new authentication backend. When Django detects an outdated supported password representation, the server verifies the original password and updates the hash to the configured Argon2id format. A concurrent credential change stops the update. This does not issue a new password, invalidate outstanding reset tokens or grant a session before MFA. Existing browser sessions bound to the old hash must sign in again. Rollback of the function does not restore weaker hashes. Keep Argon2 support in any compatible application rollback.
