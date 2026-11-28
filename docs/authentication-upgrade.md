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
It is a local administration command, not a daily assistant tool. New identities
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
API keys cannot create, list, or revoke API keys. Manage keys through an OIDC
session. Read keys cannot upload, change settings, delete media, or pair devices.

MCP and text capture are disabled by default. Enabling a tool does not change a
key's scopes. Family sharing and remote client authentication require their own
implementation and validation; these changes do not claim that the complete
v0.2.0 release is ready for a household deployment.

Review rollback carefully: reverting to the old authentication code also restores
its email-based account-linking behavior. The additive table may be retained;
do not delete user data or reset database volumes to downgrade.
