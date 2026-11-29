# Connecting assistant clients

OmniMemory serves MCP over streamable HTTP at `/mcp` when `mcp.enabled: true` is set in `omnimemory.yaml`.
Every request needs `Authorization: Bearer <credential>`: an OmniMemory API
key (`omni_sk_...`) or an OIDC access token from your identity provider.

| Client situation | Status |
|---|---|
| Local clients that let you set a header (Claude Code, Claude Desktop through a header-capable bridge, MCP Inspector) | Supported by the server; protocol tested in CI |
| Hosted assistants that require OAuth discovery for remote MCP servers | **Not supported yet**: OmniMemory does not publish OAuth authorization-server metadata for MCP |
| Clients reaching a Tailscale-only address from cloud servers | Not reachable: Tailscale is private by design |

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
