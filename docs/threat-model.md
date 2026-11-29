# Threat model

## Assets

Original media, transcripts and descriptions, saved text, household
relationships, OAuth tokens (Google Photos), API keys, device tokens, and
backups.

## Defended

| Threat | Control |
|---|---|
| Another household member or account reading private records | One access policy (`access.readable/writable`), explicit revocable grants, owner-only writes; tests reject direct owner filters on viewer paths |
| An assistant or API key exceeding its role | Granular scopes declared per route; read keys cannot write; sharing, credential management, and undoing deletions require an interactive session |
| Account takeover through email or a forged subject | Issuer and subject binding; legacy accounts need explicit administrator binding |
| Referencing someone else's object | Upload reservations and database-backed ownership before signing or ingest |
| Stored script on the app origin | Upload types limited to media and plain documents; object responses carry `Content-Security-Policy: sandbox` and `nosniff` |
| Leaking the Google token | Media downloads only go to `*.googleusercontent.com` over HTTPS |
| Forged device tokens | Pairing refuses the published default `DEVICE_TOKEN_SECRET` outside development |
| Prompt injection from photos, OCR, transcripts | Memory content is wrapped as untrusted data, closing tags are neutralized, and models have no administrative tools |
| Secrets in logs | Bearer tokens, API keys, signatures, OAuth codes, and URL passwords are redacted from every log record |
| Unnoticed misuse | Every authenticated write is audited (actor, credential, route, target IDs, status), without bodies |
| Lost work and resurrected deletions | Durable job outbox; tombstones for deletions, re-imports, and restores |
| Network exposure | Only a loopback-bound gateway is published; databases and storage are internal |

## Not defended

- An administrator with direct disk or database access can read everything.
- Copies made in other systems (assistant chats, Notion, Obsidian) are
  outside OmniMemory's control.
- Model providers receive the media and text sent for analysis.
- A compromised host or container image.
