# Wildcard Subdomain Setup

Apps can be served at `{app-name}.{your-domain}` (e.g. `corework.woltspace.com`) through your lodge's named Cloudflare tunnel. This gives stable, auth-protected URLs with zero per-app configuration.

## Prerequisites

- A Cloudflare account with your domain's DNS managed by Cloudflare
- A named tunnel already configured (see `woltspace-cloudflare` skill, sub-doc `setup.md`)
- Environment variables set in `wolts/.env`:
  - `CLOUDFLARE_API_TOKEN` — API token with DNS:Edit, Tunnel:Edit, Access:Edit permissions
  - `CLOUDFLARE_ACCOUNT_ID` — your Cloudflare account ID
  - `CLOUDFLARE_ZONE_ID` — zone ID for your domain
  - `CLOUDFLARE_TUNNEL_TOKEN` — tunnel run token
  - `CLOUDFLARE_TUNNEL_URL` — your lodge URL (e.g. `https://jerpint.woltspace.com`)

## Setup steps

> **One lodge per domain for `*`:** a `*` wildcard DNS record can point to only one tunnel, so it can serve only one lodge per domain. A second lodge on the same domain needs individual per-app DNS + tunnel ingress rules instead of `*` (or its own domain), and should **reuse the existing `*.yourdomain.com` Access login** — creating a second `*.yourdomain.com` Access application causes sharing to refuse.

### 1. Cloudflare Access policy (do this first)

Create the Access application and policy **before** opening any route. Without this step nobody can be invited to an app by email, and a public link is open to anyone who knows the URL as soon as DNS and ingress are live. With it, visitors of a public link have to sign in too:

```bash
# Create Access application
APP_RESULT=$(curl -X POST \
  "https://api.cloudflare.com/client/v4/accounts/${CLOUDFLARE_ACCOUNT_ID}/access/apps" \
  -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN") \
  -H "Content-Type: application/json" \
  --data '{
    "name": "woltspace-apps",
    "domain": "*.yourdomain.com",
    "type": "self_hosted",
    "session_duration": "24h"
  }')

# Extract app ID
APP_ID=$(echo "$APP_RESULT" | python3 -c "import sys,json; print(json.load(sys.stdin)['result']['id'])")

# Create allow policy
curl -X POST \
  "https://api.cloudflare.com/client/v4/accounts/${CLOUDFLARE_ACCOUNT_ID}/access/apps/${APP_ID}/policies" \
  -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN") \
  -H "Content-Type: application/json" \
  --data '{
    "name": "allow-owner",
    "decision": "allow",
    "include": [{"email": {"email": "your-email@example.com"}}],
    "exclude": [],
    "require": []
  }'
```

The auth cookie is scoped to `.yourdomain.com`, so logging in once (at the lodge or any app) grants access to all subdomains for the session duration.

**Guests need a login method they can use.** A new Zero Trust organization offers only the "Cloudflare" login, for members of the Cloudflare account. To invite anyone else, turn on **One-time PIN** (emailed codes) yourself in the Cloudflare dashboard: **Zero Trust → Integrations → Identity providers → Add new identity provider → One-time PIN** (older dashboards: **Settings → Authentication → Login methods**). The lodge's API token cannot: Cloudflare answers 403.

One-time PIN turns on for every Access application whose login methods are not limited. To have emailed codes on `*.yourdomain.com` only, first limit the other applications (such as the Lodge itself) to their chosen login method.

`woltspace app share` checks this and invites nobody while guests could not sign in. A token without **Access: Organizations, Identity Providers, and Groups: Read** still shares, but cannot check it. Step by step: [Let someone open your app](share-an-app.md).

### 2. Tunnel ingress rule

Add a wildcard ingress rule that routes `*.yourdomain.com` to the FastAPI server. This must include all existing rules (the API replaces the entire config):

```bash
curl -X PUT \
  "https://api.cloudflare.com/client/v4/accounts/${CLOUDFLARE_ACCOUNT_ID}/cfd_tunnel/${TUNNEL_ID}/configurations" \
  -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN") \
  -H "Content-Type: application/json" \
  --data '{
    "config": {
      "ingress": [
        {"hostname": "your-lodge.yourdomain.com", "service": "http://localhost:7777"},
        {"hostname": "*.yourdomain.com", "service": "http://localhost:7777"},
        {"service": "http_status:404"}
      ]
    }
  }'
```

**Important:** The wildcard rule must come AFTER any specific hostname rules (like the lodge or apps with dedicated ports like `deck`). Cloudflare matches rules top-to-bottom, first match wins. The catch-all `http_status:404` must always be last.

Find your `TUNNEL_ID` with:
```bash
curl "https://api.cloudflare.com/client/v4/accounts/${CLOUDFLARE_ACCOUNT_ID}/cfd_tunnel?is_deleted=false" \
  -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN") | python3 -m json.tool
```

### 3. Wildcard DNS record

Add a `*.yourdomain.com` CNAME pointing to your tunnel:

```bash
curl -X POST \
  "https://api.cloudflare.com/client/v4/zones/${CLOUDFLARE_ZONE_ID}/dns_records" \
  -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN") \
  -H "Content-Type: application/json" \
  --data '{
    "type": "CNAME",
    "name": "*",
    "content": "YOUR_TUNNEL_ID.cfargotunnel.com",
    "proxied": true
  }'
```

Replace `YOUR_TUNNEL_ID` with your tunnel UUID.

### 4. Register the apps login with the lodge

Run `woltspace access setup`, so that the lodge checks this login itself:

```bash
woltspace access setup
```

Who can open an app, and what each choice needs: [the apps skill](../container/skills/apps/SKILL.md#who-can-open-an-app).

## How it works

```
Browser → corework.yourdomain.com
  → Cloudflare Access (auth check at the edge)
  → Cloudflare Tunnel (wildcard ingress rule)
  → localhost:7777 (FastAPI server)
  → subdomain proxy middleware (extracts app name from hostname)
  → proxy to localhost:{app_port}
  → response flows back
```

The server reads `CLOUDFLARE_TUNNEL_URL` at boot to determine the parent domain. When a request arrives at `corework.woltspace.com`, the middleware strips `.woltspace.com` to get the app name, looks up the running app's port, and proxies the request. The app sees clean requests at `/` on its own port — no path prefixes, no URL rewriting.

## Fallback: quick tunnels

Lodges without a custom domain (`CLOUDFLARE_TUNNEL_URL` not set) automatically fall back to per-app quick tunnels with random `trycloudflare.com` URLs. The `public: true` flag in `woltspace.json` triggers this. No additional setup needed.

## Verifying the setup

```bash
# Check DNS resolves
dig corework.yourdomain.com

# Test from inside the container (bypasses Access)
curl -H "Host: corework.yourdomain.com" http://localhost:7777/

# Test from outside (should get Access login page)
curl -sL https://corework.yourdomain.com/ | grep -i "cloudflare"
```

## Troubleshooting

- **"Open this app from your Lodge" (403):** the app is private, stopped or missing. `woltspace app access <app>` says which, and the fix.
- **DNS not resolving:** Wildcard CNAME may need a few minutes to propagate. Check with `dig *.yourdomain.com @1.1.1.1`.
- **No Access challenge:** The Access application may not be created, or the domain pattern doesn't match. Check Access apps in the Cloudflare Zero Trust dashboard.
- **Tunnel not routing:** Verify the wildcard ingress rule exists. The tunnel config is a full replacement — make sure you included ALL rules when updating.
