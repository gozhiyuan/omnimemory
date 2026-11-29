# Authentication and credential upgrade

Authentication is enabled by default. A local development bypass requires both
`AUTH_ENABLED=false` and `ALLOW_INSECURE_DEV_AUTH=true`. That bypass uses one
shared test identity and must not be used for a family or remote deployment.

## Preserve existing accounts

Migration `014` adds explicit OIDC issuer/subject bindings without changing or
deleting existing users, memories, API keys, or profile data. Matching an email
address or putting an existing user UUID in `sub` no longer grants that account.
Tokens must contain an expiration, issuer and subject; configure the trusted
issuer, audience and JWKS endpoint. `sub` is the identity claim; the historical
`OIDC_USER_ID_CLAIM` setting no longer selects arbitrary profile claims.

An existing account with the same verified email is blocked pending review,
rather than automatically linked. Before a user signs in after upgrade, the
database administrator must verify their exact issuer/subject in the trusted
identity provider and bind it to the existing user. Back up the database first.

```bash
cd services/api
uv run python -m app.db.migrator
uv run python -m app.scripts.bind_oidc_identity \
  --user-id <existing-user-uuid> \
  --issuer https://<trusted-issuer>/ \
  --subject <verified-provider-subject>
# Review the dry run, then repeat the same command with --apply.
```

Use the issuer exactly as it appears in a validated token, including its trailing
slash. Do not guess a subject from an email, display name, or unverified token.
The command refuses to reassign an identity already bound to another account.
It is a local administration command, not a daily assistant tool.

Until every pre-upgrade account has a binding, the API refuses to create new
accounts (HTTP 409) so that a user whose token lacks a verified email is not
silently given a new, empty account. The seeded development user is excluded;
its data is claimed separately. After binding or deliberately retiring every
existing account, set `OIDC_LEGACY_REVIEW_COMPLETE=true` to allow new sign-ups.

### Claiming data created without authentication

Uploads made while authentication was disabled belong to the seeded
development user. After backing up and binding the person's login, move that
data to them:

```bash
uv run python -m app.scripts.claim_legacy_data --to <user-uuid>          # dry run: counts per table
uv run python -m app.scripts.claim_legacy_data --to <user-uuid> --apply
```

The claim covers every table with a `user_id` column and runs in one
transaction. Claimed data stays private (no household grants). Legacy API keys
are revoked rather than transferred. The person's own settings win over legacy
settings. Vector ownership is updated afterwards. A conflict, such as an
existing daily summary for the same date, stops the claim with nothing
changed. The old `migrate_user_id` script is retired because it linked
accounts by email.

### Upgrading an instance that ran with authentication disabled

`AUTH_ENABLED` now defaults to `true`. An existing `.env` with
`AUTH_ENABLED=false` and no `ALLOW_INSECURE_DEV_AUTH=true` returns HTTP 503 for
every request. Either configure OIDC, or for a local-only instance add
`ALLOW_INSECURE_DEV_AUTH=true`. New identities
receive separate accounts; unverified email claims are not stored as identity.

## API keys

New API keys default to `memory:read`. Grant `memory:write` separately only when
needed. `memory:write` permits ingestion and upload URL creation, not deletion,
correction, device pairing, reprocessing, or settings changes. Those operations
require separate `memory:correct`, `memory:delete`, `memory:reprocess`, or
`device:manage` capabilities where supported. Settings and integration
authorization require an interactive session. Existing `read` remains a read
alias; historical `write` retains its broad legacy mutation capability for
compatibility. Replace broad legacy keys with scoped keys during upgrade.
A write capability does not imply a read capability; select both if needed.
Chat, agent, and other legacy mutation routes do not yet have granular
capabilities and still require the historical broad `write` scope.
API keys cannot create, list, or revoke API keys. Manage keys through an OIDC
session. Read keys cannot upload, change settings, delete media, or pair devices.

MCP and text capture are disabled by default. Enabling a tool does not change a
key's scopes. Family sharing and remote client authentication require their own
implementation and validation; these changes do not claim that the complete
v0.2.0 release is ready for a household deployment.

Review rollback carefully: reverting to the old authentication code also restores
its email-based account-linking behavior. The additive table may be retained;
do not delete user data or reset database volumes to downgrade.
