# Home runtime foundation

`compose.home.yml` runs a production web build, API, worker and scheduler behind one loopback HTTP entry point. Postgres, Valkey, Qdrant and RustFS have no published host ports. Tailscale Serve can terminate HTTPS in front of the gateway after the operator has reviewed their tailnet access policy.

The primary v0.2.0 home deployment is Apple Silicon macOS with Docker Desktop and Compose v2. A Mac mini is recommended for continuous use. Other compatible Apple Silicon Macs can use the same setup. An external media SSD is optional. Linux x86_64 with Docker Engine and Compose v2 has passed container-level runtime checks as a compatibility path. Track the real Mac and phone checks in the [release validation checklist](release/v0.2.0/VALIDATION.md).

This profile runs the home stack separately from the existing development stack. It does not deploy anything automatically, set up an identity provider, publish a tunnel or migrate an existing media disk. Backups, verification and restore are covered in [backup-restore.md](backup-restore.md) and by `omni home backup|verify|restore`.

For Gemini, Claude Code, and a single journal destination, follow the [recommended household test setup](recipes/assistant-recipes.md#recommended-first-setup).

## Configure a new test instance

1. Install Docker Desktop with Compose v2 on the Mac. Keep the existing production instance separate while testing this profile. Configure Docker Desktop file sharing for the selected media directory.
2. Copy `.env.home.example` to `.env.home` and restrict its permissions (`chmod 600 .env.home`). The real file contains server credentials and must remain untracked. Use long independently generated random values. `REDIS_PASSWORD` must use URL-safe letters, digits, `_` or `-` because it enters a Redis URL.
   Then copy `omnimemory.example.yaml` to `omnimemory.yaml` (the path in `OMNI_CONFIG_FILE`). That file holds models, feature switches and limits; it is mounted read-only into the API, worker, scheduler and backup containers. Credentials are refused there, and `.env.home` may only contain keys that `compose.home.yml` reads, so preflight fails if an application setting such as `MCP_ENABLED` is left in `.env.home`. Restart the services after editing `omnimemory.yaml`.
3. Choose an **existing** media directory. For an external SSD, set `OMNI_MEDIA_MOUNTPOINT` to its actual mount root, such as `/Volumes/MemorySSD`, and `OMNI_MEDIA_DIRECTORY` to an existing child directory. Leave the mountpoint empty only when intentionally using a directory on the internal disk. The startup helper never creates or formats a directory or disk.
4. Generate a UUID for `OMNI_MEDIA_ID`, for example with `python3 -c 'import uuid; print(uuid.uuid4())'`. Initialize the identity marker only after checking the selected directory:

   ```bash
   python3 scripts/home_preflight.py --env-file .env.home --initialize-media
   ```

   Initialization creates only `.omnimemory-media-id` in that directory. An existing marker with another identity is rejected and never overwritten. Do not copy markers to unrelated empty directories to bypass a disk check.
5. Configure an OIDC public client with PKCE and exact redirect/logout URL `<OMNI_PUBLIC_BASE_URL>/`. Enter the issuer, audience, JWKS, client ID, authorization and token endpoints. The API profile forces authentication on. Public frontend OIDC configuration is baked into the web image; model/API credentials are not build arguments.
6. Use a stable HTTPS origin, such as the Mac's approved Tailscale Serve hostname, as `OMNI_PUBLIC_BASE_URL` **without a trailing slash**. This is not an arbitrary frontend-only setting: it also determines the presigned-media endpoint, app return location and Google OAuth callback.
7. Start the isolated test instance:

   ```bash
   python3 scripts/home_up.py --env-file .env.home --project-name omnimemory-home-test
   ```

The helper validates the literal configuration, checks the actual SSD mount when configured, matches the directory identity marker, checks free space and writability, then runs quiet Compose validation and startup. It never prints the expanded Compose configuration containing credentials. Run the helper after every intentional stop/start rather than invoking `docker compose up` directly.

`--no-build` reuses existing local application images. Rebuild after changing frontend OIDC settings or the public origin. The helper accepts literal `.env.home` values and explicit environment overrides; it rejects interpolation rather than evaluating shell expressions. Quote values containing spaces.

## Service behavior

| Service | Responsibility | Persistence / startup |
| --- | --- | --- |
| `gateway` | Built React application, `/api/` proxy and signed `/objects/` requests | Only published port: `127.0.0.1:8080` by default; waits for API health |
| `api` | Authenticated domain endpoints | Waits for one successful migration job, bucket initialization and broker health |
| `worker` | Existing media processing tasks | Managed process; bounded initial concurrency; waits for API health |
| `beat` | Existing scheduled tasks | Schedule file in a named volume; run exactly one scheduler |
| `migrate` | Existing SQL migration runner | One-shot job; API's default migration command is overridden to avoid concurrent migration on every replica |
| `storage-init` | Create/check the private originals bucket | One-shot job with bounded readiness retries; credentials remain server-side |
| `postgres` | Domain and task records | Named volume; health checked |
| `redis` | Broker/cache | Password plus AOF with `appendfsync everysec`; named volume |
| `qdrant` | Existing vector index | Named volume; internal network only |
| `rustfs` | Private media objects | Explicit bind mount with `create_host_path: false`; console disabled and no host port |

No fixed `container_name` is used, so project names isolate container and named-volume identities. Two instances also need different `OMNI_HTTP_PORT`, separate environment files and separate media directories/IDs. They must not run concurrent migrations or independent object-store processes against one shared production directory.

Named volumes for Postgres, index, broker and scheduler live in Docker's data location. They do not automatically move to an external SSD. The explicit media bind mount is the only selected external directory in this foundation. Docker Desktop VM storage must still have adequate space.

## Presigned media on the same origin

The browser uses `VITE_API_URL=/api`. Existing storage code signs the internal endpoint `http://rustfs:9000`, then rewrites its URL to `<OMNI_PUBLIC_BASE_URL>/objects`. The gateway removes `/objects`, restores `Host: rustfs:9000`, preserves the query string and forwards the request to the internal object store for signature verification.

Only the configured private bucket path is proxied, only GET/HEAD/PUT are allowed there, and a signature query field is required. S3 remains responsible for validating the signature; the gateway check alone does not authorize a request. Bucket creation/listing and the storage console are not published. Gateway access logs are off because request paths and query strings may include personal metadata, OAuth codes or signed capabilities. Responses use `Cache-Control: no-store`; the proxy does not cache private objects or API responses.

Test actual upload, Unicode original filenames, signed expiration, video/audio Range requests and provider signature behavior against the selected RustFS image before claiming media access works remotely. A signed URL is a temporary bearer capability; a user who receives it can use it until it expires. Object authorization is checked when issuing it.

## Private remote access

After validating the local test gateway, the operator can configure Tailscale Serve to forward their HTTPS origin to `http://127.0.0.1:8080` (or the selected port). A typical command is:

```bash
tailscale serve --bg http://127.0.0.1:8080
```

Check the installed Tailscale version's command help and access-control policy before applying this on a real host. This profile never runs that command. Use Serve for private tailnet access, and test from both spouses' approved phones on cellular data. Application OIDC identity and resource permissions still apply. This does not grant a cloud-hosted ChatGPT client a route into the tailnet or automatically enable MCP.

For Google Photos, register the exact callback `<OMNI_PUBLIC_BASE_URL>/api/integrations/google/photos/callback`. Configure its server-side client ID/secret only when using that integration. Reusing an old Picker session is not continuous full-library synchronization.

Private Tailscale Serve is the v0.2.0 remote-access path. Cloudflare Tunnel and Access are future deployment options. The home profile uses local RustFS. R2 and other external S3 storage need a separate profile and validation for signed transfers and backup/restore. Keep infrastructure and storage administration on the internal network. Hosted MCP requires its own authentication.

## Status, stop and recovery

Use the same environment file and project name for lifecycle commands:

```bash
docker compose --env-file .env.home --project-name omnimemory-home-test -f compose.home.yml ps
docker compose --env-file .env.home --project-name omnimemory-home-test -f compose.home.yml stop
```

`stop` preserves data. Do not run `down --volumes` for a real memory library. Keep the Mac awake and connected; its screen can turn off. FileVault unlock, Docker Desktop startup and host connectivity still determine whether the service returns after a reboot or power failure.

The preflight checks run at intentional startup, not continuously inside the running object server. They do not guarantee safe hot-unplug behavior. Stop writes before disconnecting an external disk, and verify its marker/mount before restarting. Docker auto-restart does not re-run the host helper. A persistent runtime disk guard, disk-full behavior during requests and disk migration are not implemented. Processing jobs are recorded in Postgres before they are queued: a job whose worker dies is retried within about five and a half minutes (a 5-minute heartbeat timeout plus the 30-second sweep; a long healthy model call is never retried, because its stage holds the job lock), and a broker restart loses no jobs. Backups are coherent (taken with writers stopped) and restores reapply later deletions.

Keep a recoverable backup before applying schema changes or importing existing data. This standalone profile does not adopt, copy, reset or relabel the existing development volumes. Restoring a database and object library must be verified together; NAS redundancy is not a backup.

## Verification and remaining gates

Local checks that do not start services:

```bash
python3 -m unittest discover -s tests/home -v
docker compose --env-file .env.home -f compose.home.yml config --quiet
```

The second command requires Docker Compose and completed non-placeholder configuration. Do not run plain `compose config` in shared logs because it expands credentials.

Tests cover missing paths, explicit marker initialization, wrong identity, unmounted external storage, low space, symlink markers and dotenv parsing without command execution. Static checks cover loopback-only publication, persistent broker/scheduler volumes, single migration ordering and public-only browser build arguments. Passing those checks is not evidence of a running Docker/ARM64 system.

Before home beta/RC, record actual container builds, ARM64/AMD64 image support, OIDC login for both users, SSD disconnect/full behavior, one real media upload-to-search path, phone cellular access, signed media and Range playback, worker/broker restarts, upgrades and verified backup restoration. Image-family tags in the template and the inherited API Dockerfile are not audited release digest locks; resolve and record tested images and dependency locks before an RC deployment. No real Mac, account, tunnel or private dataset is modified by these configuration files.

References: [Docker Compose service configuration](https://docs.docker.com/reference/compose-file/services/) and [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve).

## Optional text and MCP capabilities

In `omnimemory.yaml`, set `text.capture_enabled: true` to enable private text
saves. `mcp.enabled: true` additionally exposes the authenticated endpoint at
`<OMNI_PUBLIC_BASE_URL>/api/mcp/`. To permit selected text capture through MCP,
also set `mcp.text_capture_enabled: true` and grant the connecting
credential `memory:write`. Read access separately requires `memory:read`. All
three features default to disabled; enabling a tool does not change scopes.

These settings do not establish cloud-assistant reachability or client OAuth
support. A phone's private Tailscale route alone is insufficient. The text-memory
PR documents actual protocol coverage and the remaining account/client limits.
