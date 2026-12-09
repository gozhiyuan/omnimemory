# Set up OmniMemory on a Mac mini

Follow this guide from a fresh checkout through **Pixel upload over Tailscale → Gemini processing → Codex recall → an approved Notion journal write**. Start with synthetic files and an empty test library. The [validation checklist](release/v0.2.0/VALIDATION.md) records the results. The regular Android ChatGPT plugin is a [separate pilot](release/v0.2.0/VALIDATION.md#hosted-chatgpt-pilot).

The examples use an Apple Silicon Mac, Docker Desktop, private Tailscale Serve, Authentik for login, local RustFS, and one Gemini API key. Commands run on the Mac unless a step says otherwise.

## 1. Install the prerequisites and clone develop

1. Install [Docker Desktop for Apple Silicon](https://docs.docker.com/desktop/setup/install/mac-install/) and open it. Wait for the engine to start.
2. Install [Tailscale for macOS](https://tailscale.com/docs/install/mac) and Tailscale from Google Play on the Pixel. Join the Mac and phone to the same tailnet. If the `tailscale` command is missing, turn on **CLI integration** in the standalone Mac client's settings. [Mac CLI instructions](https://tailscale.com/docs/reference/tailscale-cli?tab=macos)
3. Check the Mac tools.

   ```bash
   uname -m
   git --version
   python3 --version
   docker info --format '{{.ServerVersion}}'
   docker compose version
   tailscale status
   ```

   Expect `arm64`, Python 3.11 or newer, a responsive Docker engine with Compose v2, and the Mac connected to your tailnet. Install [Python for macOS](https://www.python.org/downloads/macos/) if the installed version is older. The host Python only runs the setup helper scripts, and the app runs in Docker. If you also install the API on the Mac with `uv sync`, use `uv sync --python 3.11`, because `pillow-heif` can fail to build on newer Python releases such as 3.14.
4. Clone into a new directory. If you already have a checkout, this keeps the test configuration and media separate.

   ```bash
   git clone --single-branch --branch develop https://github.com/gozhiyuan/omnimemory.git "$HOME/omnimemory-home-test"
   cd "$HOME/omnimemory-home-test"
   git rev-parse --short HEAD
   docker compose ls
   tailscale serve status
   ```

   This walkthrough uses Compose project `omnimemory-home-test`, local gateway port `8080`, and Tailscale HTTPS port `443`. If a running instance already uses one of those ports, pick a free local port such as `18080` and a different Serve HTTPS port such as `10000`. Use the resulting URL consistently, including its port, and keep the existing instance's project, media directory, and environment file separate. Record the commit for your test notes.

## 2. Create the private OmniMemory URL

In the Tailscale admin console, enable MagicDNS and HTTPS certificates if Serve prompts for them. Check that the tailnet policy lets the test devices reach the Mac on the selected Serve ports. If you name the Mac for this test, choose a hostname you are comfortable appearing in public certificate transparency logs.

```bash
tailscale serve --bg http://127.0.0.1:8080
tailscale serve status
```

Copy the HTTPS URL shown by Serve. The examples below use `https://memory-mac.example-tailnet.ts.net`. Replace that entire sample host with the actual host from your Mac. If you use an alternate port, pass `--https=10000` and forward to the matching local port. Use **Serve** for private tailnet access. The app route can return a gateway error until OmniMemory starts. [Serve command reference](https://tailscale.com/docs/reference/tailscale-cli/serve)

## 3. Set up the sign-in provider

If you already have a reachable Authentik or another compatible OIDC server, create a dedicated test application there and skip the installation below. The web client needs a **public authorization-code client with PKCE**, and the API needs a **signed JWT access token** with a matching issuer and audience.

### Install a separate test Authentik instance

1. Open a second Terminal and create a new directory. Download Authentik's Compose file and create a separate credentials file.

   ```bash
   mkdir -m 700 "$HOME/omni-test-authentik"
   cd "$HOME/omni-test-authentik"
   curl -fsSL https://docs.goauthentik.io/compose.yml -o compose.yml
   (
     set -C
     umask 077
     {
       printf 'PG_PASS=%s\n' "$(openssl rand -hex 24)"
       printf 'AUTHENTIK_SECRET_KEY=%s\n' "$(openssl rand -hex 40)"
     } > .env
   )
   ```

2. Open the downloaded `compose.yml`. Under the existing `server:` service, replace its entire `ports:` list with the loopback mapping below. This publishes only HTTP port `19000` on the Mac. The Tailscale route will supply HTTPS.

   ```yaml
   ports:
     - "127.0.0.1:19000:9000"
   ```

3. Start Authentik, then give it a different private HTTPS port on the same Tailscale hostname.

   ```bash
   docker compose -p omni-test-authentik pull
   docker compose -p omni-test-authentik up -d
   docker compose -p omni-test-authentik ps
   tailscale serve --bg --https=8443 http://127.0.0.1:19000
   tailscale serve status
   ```

4. Open the new **`:8443`** HTTPS URL in the Mac browser. If it does not open the setup flow automatically, append `/if/flow/initial-setup/`. Complete the `akadmin` setup from that HTTPS URL and set a unique admin password. Keep the separate Authentik project running for phone sign-in. [Authentik Docker setup](https://docs.goauthentik.io/install-config/install/docker-compose/)

### Create the public OIDC client and two test users

1. In the Authentik Admin interface, open **Applications → Applications → New Application**. Name it **OmniMemory Home Test**, use the slug `omnimemory-home-test`, and select **OAuth2/OIDC** as the provider.
2. On the provider form use these values.

   | Field | Value for this walkthrough |
   | --- | --- |
   | Authorization flow | A standard provider authorization flow such as the default implicit-consent flow. The browser still uses the authorization-code grant with PKCE. |
   | Client type and ID | **Public**, with client ID `omnimemory-home-test`. If you keep Authentik's generated ID, copy it for both the client ID and expected audience below. |
   | Redirect URI | **Strict**, with your actual app URL plus one trailing slash, for example `https://memory-mac.example-tailnet.ts.net/`. Include your alternative Serve port if you chose one. Use the app URL, without the Authentik `:8443` port. |
   | JWT signing key | Select an RSA signing certificate, such as Authentik's internal JWT certificate. OmniMemory expects RS256 by default. |
   | Scope mappings | `openid`, `profile`, `email`, `offline_access`. Enable authorization code and refresh token if the form exposes grant choices. |
   | Issuer mode | Use the per-provider issuer so discovery includes `/application/o/omnimemory-home-test/`. |

3. In **Directory → Users**, create two active, ordinary test users and set passwords. Use separate users for the Pixel and the second account. Under **Directory → Groups**, put them in a test group. In the OmniMemory application’s **Policy / Group / User Bindings**, bind the group to the application. Use the two ordinary accounts to test OmniMemory. Authentik's default email scope sends `email_verified=false`, so OmniMemory stores no email for these users. Sign-in still works, because accounts are keyed on the token's issuer and subject.
4. Open the discovery URL below with your real Authentik hostname and port. Copy the endpoint values rather than inferring them from a URL you used during bootstrap.

   ```bash
   curl -fsS 'https://memory-mac.example-tailnet.ts.net:8443/application/o/omnimemory-home-test/.well-known/openid-configuration' | python3 -m json.tool
   ```

   Confirm that `issuer`, `authorization_endpoint`, `token_endpoint`, and `jwks_uri` use the expected HTTPS origin. Open `jwks_uri` and check that the `keys` list contains a public RSA key. For sign-out, register the same app URL with its trailing slash as a post-logout redirect. Authentik 2026.11 has no separate post-logout field, so add a second **Redirect URI** entry with the same URL and set its type to **Logout**. [Create an Authentik provider](https://docs.goauthentik.io/add-secure-apps/providers/oauth2/create-oauth2-provider/) · [Application group bindings](https://docs.goauthentik.io/add-secure-apps/applications/manage_apps)

## 4. Create the media directory and configuration

1. Return to Terminal in the OmniMemory checkout. For a small first test, create an empty media directory on the Mac's internal disk. The parent limits access to your macOS user. The test-only media directory lets the RustFS container write through the bind mount.

   ```bash
   cd "$HOME/omnimemory-home-test"
   mkdir -m 700 "$HOME/.omnimemory-home-test-data"
   mkdir -m 777 "$HOME/.omnimemory-home-test-data/media"
   printf '%s\n' "$HOME/.omnimemory-home-test-data/media"
   ```

   For the SSD test, use an empty child of your already mounted SSD, such as `/Volumes/MemorySSD/omnimemory-test-media`, and put the mount root in `OMNI_MEDIA_MOUNTPOINT`. Add the actual path to Docker Desktop file sharing if Docker refuses the mount. Use the existing disk format and keep an existing media library out of the test directory.
2. Copy the templates from the fresh checkout. Generate distinct local values for the storage ID and credentials. Copy the printed values into the file, keeping them on the Mac.

   ```bash
   cp -n .env.home.example .env.home
   chmod 600 .env.home
   cp -n omnimemory.example.yaml omnimemory.yaml
   python3 -c 'import uuid; print("OMNI_MEDIA_ID=" + str(uuid.uuid4()))'
   for key in POSTGRES_PASSWORD REDIS_PASSWORD S3_ACCESS_KEY_ID S3_SECRET_ACCESS_KEY DEVICE_TOKEN_SECRET; do
     printf '%s=%s\n' "$key" "$(openssl rand -hex 24)"
   done
   ```

3. Edit `.env.home` and replace each matching entry in place. Paste literal paths and URLs. In the example, `/Users/your-login` represents the actual absolute path printed above.

   | Entry | What to enter |
   | --- | --- |
   | `OMNI_PUBLIC_BASE_URL` | OmniMemory's Serve URL, without the trailing slash |
   | `OMNI_HTTP_PORT` | `8080` or your chosen local gateway port |
   | `OMNI_MEDIA_DIRECTORY` | The existing absolute media path |
   | `OMNI_MEDIA_MOUNTPOINT` | Empty for the internal disk, or the exact mount root for your external SSD |
   | `OMNI_MEDIA_ID` | The generated UUID |
   | `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `DEVICE_TOKEN_SECRET` | The five generated values |
   | `OIDC_ISSUER_URL`, `OIDC_JWKS_URL` | Discovery's `issuer` and `jwks_uri`, character for character |
   | `OIDC_CLIENT_ID`, `OIDC_AUDIENCE` | The Authentik client ID for both in this example |
   | `OIDC_AUTH_URL`, `OIDC_TOKEN_URL`, `OIDC_LOGOUT_URL` | Discovery's `authorization_endpoint`, `token_endpoint`, and `end_session_endpoint`. Leave logout URL empty if the provider has no compatible endpoint. |
   | `OMNI_CONFIG_FILE` | `./omnimemory.yaml` |
   | `OMNI_BACKUP_DIRECTORY` | For the first synthetic test, leave the template's placeholder path. Only the backup command reads it, and the stack starts without it. For real data, use an existing directory on a separate backup disk. |
   | `GEMINI_API_KEY` | Your dedicated Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey). Keep the other provider keys empty for the first test. |

4. In `omnimemory.yaml`, edit the existing sections in place. Enable the browser's private text capture for the fixture and enable read-only MCP.

   ```yaml
   text:
     capture_enabled: true
   mcp:
     enabled: true
     text_capture_enabled: false
   ```

   The template uses `gemini-3.5-flash-lite` for photos, video, audio, and chat. Google no longer serves the Gemini 2.5 text models (`gemini-2.5-flash-lite`, `-flash`, `-pro`) to new API users: they still appear in the model list, but requests return `404 ... no longer available to new users`. If you copied an older `omnimemory.yaml`, replace those names. Pick models listed in `services/api/app/ai/usage.py`, because unlisted models count as unpriced against the AI budget. Keep the embedding profile unchanged for an existing index. Use the paid fixture evaluation below to verify the model and key combination before using personal media. [Gemini models](https://ai.google.dev/gemini-api/docs/models) · [Embedding profile migration](embedding-profiles.md)

## 5. Start OmniMemory and check the services

From the repo root, initialize the empty test directory once, validate the profile, and start the isolated project.

```bash
python3 scripts/home_preflight.py --env-file .env.home --initialize-media
python3 scripts/home_up.py --env-file .env.home --project-name omnimemory-home-test
```

Use this helper in the same Terminal for the rest of the steps. It keeps the test project name consistent.

```bash
omni_compose() {
  docker compose --env-file .env.home --project-name omnimemory-home-test -f compose.home.yml "$@"
}
omni_compose ps -a
curl -fsS http://127.0.0.1:8080/api/health/
```

Use your chosen local port in the health check. Expect `{"status":"ok"}`. The `migrate` and `storage-init` jobs should exit with code zero. The gateway, API, worker, scheduler, and data services should be running.

Verify the API can reach Authentik's public signing keys from inside Docker. The command prints the key count without printing credentials.

```bash
omni_compose exec -T api /app/.venv/bin/python -c 'import json, os, urllib.request; response = urllib.request.urlopen(os.environ["OIDC_JWKS_URL"], timeout=10); print("OIDC signing keys:", len(json.load(response)["keys"]))'
```

Expect at least one key. If it fails while the Mac browser can open the same URL, resolve the Docker Desktop DNS or VPN path, or use an identity-provider URL reachable by both Docker and the phone. Keep the issuer and the browser-facing URLs on HTTPS.

Open the **OmniMemory** Serve URL in your Mac browser, select **Sign in**, and authenticate as the first test user. Check Timeline and set **Timezone** on the Settings page to your home zone. This guide's example uses `America/Los_Angeles`. Health alone does not test OIDC.

### Check Gemini before uploading personal media

Run the offline harness to verify the six fixture files and configuration. To measure actual Gemini responses and spend, run the second command only when you intend to make paid requests. The last call can exceed the harness estimate cap. See [AI evaluation](ai-evaluation.md) for prerequisites, pricing, and how to read the result.

```bash
omni_compose exec -T api /app/.venv/bin/python -m app.scripts.ai_eval --dry-run --max-usd 0.01
omni_compose exec -T api /app/.venv/bin/python -m app.scripts.ai_eval --max-usd 0.50
```

## 6. Upload, correct, and share one test memory from the phone

1. Create a photo of a handwritten fake receipt and a short recording that says the same fictional restaurant name. Record the actual date of the fixtures.
2. On the Pixel turn **Wi-Fi off**, leave **Tailscale connected**, and open the OmniMemory HTTPS URL in Chrome. Sign in with the first test account. From **Upload**, select the two files. Record when you start, when the page reports the batch queued, and when the items finish in **Processing**. This measures transfer and processing separately.
3. In **Timeline**, open both items, play the recording, and look for its transcript or generated description. If needed, use **Fix time** in the item panel to place a fixture on the intended date. Save a second test-only phrase with an explicit event date from the **Memory** screen to test text recall independently of Gemini.
4. In **Family**, create a test household and select **Create invitation**. On the second phone or in a separate browser profile, sign in as the second test user and select **Join with an invitation**. Verify that the second user cannot see the first user's private receipt. From the receipt's detail view, select **Share with household**, check visibility for the second user, then use **Family → What I share → Stop sharing** and verify that a fresh Timeline read hides the receipt. Keep the other item private throughout.
5. For the resume test, start a larger multi-part video upload on Wi-Fi and switch to cellular while it transfers. If needed, reselect the same file to resume. Check for exactly one playable item after completion. Record the network, file size, transfer time, and processing time. [Household walkthrough](release/v0.2.0/VALIDATION.md#one-day-household-walkthrough)

## 7. Connect local Codex and write a private Notion test entry

1. Install the [Codex CLI](https://developers.openai.com/codex/cli) on the Mac. Run `codex login` and use your ChatGPT account. In OmniMemory, open **Settings → API Keys**, name a key **Codex household test**, set an expiration, and select **Create key**. The UI creates a `memory:read` key by default. Copy it when it is shown.
2. Add the two entries below to `~/.codex/config.toml`. Edit any existing entries with the same names instead of adding duplicate tables. Use the actual OmniMemory Serve URL, including any alternate port.

   ```toml
   [mcp_servers.omnimemory]
   url = "https://memory-mac.example-tailnet.ts.net/api/mcp/"
   bearer_token_env_var = "OMNIMEMORY_MCP_TOKEN"

   [mcp_servers.notion]
   url = "https://mcp.notion.com/mcp"
   ```

3. Create a private page in Notion named **OmniMemory Test Journal**. In Terminal run `codex mcp login notion` and complete Notion OAuth for the intended test workspace/account. Start a fresh local Codex session. The key is entered without appearing on screen or in shell history.

   ```bash
   OMNIMEMORY_MCP_TOKEN="$(python3 -c 'import getpass; print(getpass.getpass("OmniMemory key: "))')" codex
   ```

4. In Codex type `/mcp` and confirm both servers are connected. Ask it to use OmniMemory's `get_day_context` for the fixture date in `America/Los_Angeles`, identify the restaurant, and cite source IDs. Give it the date without the restaurant name. Verify the result in Timeline.
5. Ask Codex to draft a short journal entry with those references. After reviewing it, approve one write to **OmniMemory Test Journal** and verify the resulting entry in Notion. This uses the separate Notion connection. The OmniMemory test key can remain read-only. [Codex MCP configuration](mcp-clients.md#local-codex) · [Notion MCP setup](https://developers.notion.com/guides/mcp/get-started-with-mcp)

## 8. Add Google Photos or rehearse the upgrade after the first pass

- **Google Photos.** In a Google Cloud project, enable the **Google Photos Picker API** and configure the OAuth consent screen. For an external app in Testing, add the Google accounts you will use as test users. Create a **Web application** OAuth client with the OmniMemory origin and exact authorized redirect `<OmniMemory Serve URL>/api/integrations/google/photos/callback`. Save its client ID and secret as `GOOGLE_PHOTOS_CLIENT_ID` and `GOOGLE_PHOTOS_CLIENT_SECRET` in `.env.home`, then rerun `home_up.py` with the same test project. From **Upload → Google Photos**, connect, pick one item, and confirm it appears in Timeline. On iPhone you can also select media directly from Photos or Files in the browser. [Google Photos OAuth setup](https://developers.google.com/photos/overview/configure-your-app)
- **Existing library.** Take and verify a backup, then rehearse migration and identity binding on a restored copy. Keep the old database and bucket separate from the test project. The installed `omni home` commands target the default Compose project `omnimemory-home`; this guide uses `omnimemory-home-test`. Verify which project you are operating before using those commands. [Backup and restore](backup-restore.md) · [OIDC account binding and legacy data claim](authentication-upgrade.md)
- **Android ChatGPT.** Try the separate hosted pilot with fake data before connecting a personal library. The Pixel browser and local Codex paths can already be tested through this guide. [Hosted ChatGPT pilot](release/v0.2.0/VALIDATION.md#hosted-chatgpt-pilot)

## Troubleshooting and stop

| Symptom | First check |
| --- | --- |
| Serve returns a gateway error | Check `omni_compose ps -a`, then `omni_compose logs --tail=60 gateway api migrate storage-init`. Check the mapping in `tailscale serve status`. |
| Phone cannot open the app URL | Verify the phone is connected to the same tailnet and can reach the app HTTPS port. Verify the identity provider's `:8443` port separately. |
| Login loops or API returns 401 | Compare the actual app redirect and issuer with Authentik's settings and discovery. Check the client ID, JWT audience, and public RSA key. Rebuild with `home_up.py` after changing browser OIDC values. |
| Sign-in returns 409 after migration | Use the explicit identity binding and data claim process on the copied library. Leave `OIDC_LEGACY_REVIEW_COMPLETE` unset (it defaults to `false`) until every existing account is bound. Set it to `true` in `.env.home` only after that review, because it then allows new sign-ups alongside unbound legacy accounts. |
| Upload queues and then stalls | Open **Processing** for the error, then `omni_compose logs --tail=60 worker beat`. Check the Gemini key, model access, budget, and timeline date. |
| Codex cannot list tools | Verify the endpoint ends in `/api/mcp/`, the stack was restarted after enabling MCP, and Codex was launched with the key in its process environment. |

Stop the synthetic stack with `omni_compose stop`. Restart using the same `home_up.py` command and project name so the disk and configuration checks run again. Keep the Mac awake and Docker, Authentik, and Tailscale running when you want phone access.
