# Connecting assistant clients

OmniMemory serves MCP over streamable HTTP at `/mcp` when `mcp.enabled: true` is set in `omnimemory.yaml`.
Every request needs `Authorization: Bearer <credential>`: an OmniMemory API
key (`omni_sk_...`) or an OIDC access token from your identity provider.

| Client situation | Status |
|---|---|
| Local clients that let you set a header (Claude Code, Claude Desktop through a header-capable bridge, MCP Inspector) | Supported by the server; protocol tested in CI |
| Codex running on the Mac or another trusted tailnet device | Compatible HTTP transport and bearer-token configuration. Household run pending. |
| Hosted assistants that require OAuth discovery for remote MCP servers | **Not supported yet**: OmniMemory does not publish OAuth authorization-server metadata for MCP |
| Clients reaching a Tailscale-only address from cloud servers | Not reachable: Tailscale is private by design |

The first household setup uses Claude Code running on a computer with tailnet access. See the [recommended test recipe](recipes/assistant-recipes.md#recommended-first-setup) for the Notion or Obsidian handoff. Hosted ChatGPT can draft from evidence you manually select and paste.

## Recommended key

Create a key in Settings with `memory:read` only. Add `memory:write` only if
you enabled text capture and want "remember this". Keys can never correct,
delete, share, or manage other keys.

## Verify a connection

```bash
npx @modelcontextprotocol/inspector   # URL: https://<host>/api/mcp/, header: Authorization: Bearer omni_sk_...
```

List tools (`search_memories`, `get_memory`, `get_day_context`,
`get_changes`, and `ingest_memory` when enabled), then call `get_changes`
with `after=0`.

None of the hosted ChatGPT or Claude account integrations have been verified
against this server. Record each verified client, plan, and platform in
`docs/release/v0.2.0/VALIDATION.md`.

## Local Codex

Add the following to the local `~/.codex/config.toml`. Set the secret in
the environment of the Codex process and use a read-only OmniMemory key
for the initial test.

```toml
[mcp_servers.omnimemory]
url = "https://<home-tailnet-host>/api/mcp/"
bearer_token_env_var = "OMNIMEMORY_MCP_TOKEN"

[mcp_servers.notion]
url = "https://mcp.notion.com/mcp"
```

Run `codex mcp login notion` if testing the journal handoff. Start a new
local Codex session and use `/mcp` to check connected servers. Follow the
[one-day walkthrough](release/v0.2.0/VALIDATION.md#one-day-household-walkthrough).
See the [Codex MCP documentation](https://learn.chatgpt.com/docs/extend/mcp)
and [Notion setup](https://developers.notion.com/guides/mcp/get-started-with-mcp).

## Claude Code (first journal test)

The first assistant test uses Claude Code with a bearer header
([D-25](release/v0.2.0/DECISIONS.md)). Create a key with `memory:read` and
`memory:write`, then add the server (check `claude mcp add --help` for your
version's flags):

```bash
claude mcp add --transport http omnimemory https://<host>/api/mcp/ \
  --header "Authorization: Bearer omni_sk_..."
```

Then, in a Claude Code session:

1. "What tools does omnimemory have?" Expect the five tools above.
2. "Read my day for 2026-11-20 from omnimemory." Expect your items and
   anything a household member shared (labeled as theirs), and a note that
   coverage is not complete.
3. "Remember: <a sentence>." Expect one saved text memory.
4. "Write tonight's journal to my Obsidian vault at <folder>." For Obsidian,
   Claude Code writes the Markdown file directly; for Notion, connect Notion's
   own MCP server. OmniMemory never needs your journal app's credentials.
5. Make the journal write fail once (for example a read-only folder) and ask
   it to try again. Expect it to report "saved to memory: yes; journal:
   failed" and, on retry, not to create a second memory.

`services/api/tests/integration/test_assistant_workflow_postgres.py` checks
the OmniMemory side of these steps over the real protocol, with real API keys
and PostgreSQL: tool discovery, reads limited to the key's owner and shared
items, a read-only key refused on save, one memory after a failed journal
write and retry, a reused key with different words refused, and a disabled
save reported separately from the journal. The client's own behavior, your
account and the journal destination are the manual part; record the result
in `docs/release/v0.2.0/VALIDATION.md`.
