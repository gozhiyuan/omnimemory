# Private remote access with Tailscale (NET-01)

The home gateway listens only on `127.0.0.1:${OMNI_HTTP_PORT}` (default 8080).
Tailscale Serve publishes it to your tailnet over HTTPS. Nothing is exposed
to the public internet.

1. Install Tailscale on the Mac and each phone; sign in to the same tailnet.
2. On the Mac: `tailscale serve --bg 8080`. Note the URL,
   `https://<mac-name>.<tailnet>.ts.net`.
3. In `.env.home` set `OMNI_PUBLIC_BASE_URL` to that URL, then
   `omni home upgrade` (rebuilds the web app with it).
4. In your identity provider, add `<URL>/` as a redirect URI for the web
   client. For Google Photos, add `<URL>/api/integrations/google/photos/callback`.
5. On each phone, open the URL in the browser, sign in, and add it to the
   home screen.

## Check

- `omni home doctor` passes.
- From a phone on cellular data with Tailscale on: sign in, upload a photo,
  play a video, and complete the Google Photos connection.
- With Tailscale off, the URL does not resolve.

Cloud assistants cannot reach a tailnet address (see
[MCP clients](mcp-clients.md)). Cloudflare Tunnel is a P2 option.

These steps have not yet been run on the household Mac and phones.
