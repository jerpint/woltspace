---
name: cloudflare
description: Configure Cloudflare Tunnel and Access for woltspace — initial setup, add or remove user permissions, and wildcard app subdomains.
user_invocable: true
---

# Woltspace Cloudflare

Single skill for everything Cloudflare-related on woltspace: the named tunnel that gives the lodge a permanent URL, the Access policies that gate who can reach it, and the wildcard setup that lets public apps live at `{app}.{domain}`.

This skill routes to a sub-doc based on what the user wants. Ask first — don't run any sub-doc by default.

## What do you want to do?

Ask the user which task they need, then read the matching sub-doc and follow it step by step.

| User intent | Sub-doc | When to use |
|-------------|---------|-------------|
| First-time tunnel + Access setup | `setup.md` | No named tunnel yet, or `CLOUDFLARE_TUNNEL_TOKEN` is unset in `$WOLTSPACE_WOLTS_DIR/.env`. |
| Add a person to an existing app | `add-access.md` | Tunnel + Access already configured. Granting an email access to the lodge, the wildcard, or one specific subdomain. To invite someone to an app, use `woltspace app share` instead. |
| Remove a person from an app | `remove-access.md` | Revoking a previously-granted email. |

Quick check for which state the user is in:

```bash
source "$WOLTSPACE_WOLTS_DIR/.env"
echo "TUNNEL_TOKEN=${CLOUDFLARE_TUNNEL_TOKEN:+SET}"
echo "TUNNEL_URL=${CLOUDFLARE_TUNNEL_URL:-NOT SET}"
echo "API_TOKEN=${CLOUDFLARE_API_TOKEN:+SET}"
echo "ACCOUNT_ID=${CLOUDFLARE_ACCOUNT_ID:-NOT SET}"
```

- All four set → the tunnel was created, but its login may be missing: do the check in Step 0 of `setup.md`. If the login works and the tunnel runs, the user is probably here for `add-access.md` or `remove-access.md`.
- `TUNNEL_TOKEN` unset but `API_TOKEN` set → setup was started but tunnel never landed; resume `setup.md` from Step 4.
- All unset → fresh install; start at `setup.md` Step 1.

## Notes that apply to every sub-doc

- All sub-docs are **idempotent** — safe to re-run. If something is already in place, validate and skip.
- The shared `.env` lives at `$WOLTSPACE_WOLTS_DIR/.env`, in Docker and native lodges alike. Every Cloudflare API call reads from there.
- Required token permissions for the API token: **Cloudflare Tunnel: Edit**, **DNS: Edit** (scoped to the user's zone), **Access: Apps and Policies: Edit**, **Access: Organizations, Identity Providers, and Groups: Read**.
- Who can open an app, and what each choice needs, is one table in the woltspace apps skill, "Who can open an app". `woltspace app access <app>` says what holds now and what is in the way.
- Cloudflare Access free tier is 50 users per application. Each lodge or wildcard is one application; the limit doesn't stack across them.
- The Access auth cookie is scoped to `.{domain}`, so a user who logs into one subdomain stays logged in across every app they have access to for the session duration.
- Valid `session_duration` values: `30m`, `6h`, `12h`, `24h`, `168h`, `730h` (1 month is the max on the free plan).

## Architecture

```
Browser → subdomain.domain.com
       → Cloudflare Edge (Access: email OTP)
       → Cloudflare Tunnel (QUIC, auto-reconnect)
       → localhost:7777 (FastAPI)
```

- **Auth at the edge** — unauthorized requests never reach the lodge.
- **Auto-reconnect** — named tunnels survive network blips, same URL persists across restarts.
- **One switch**: a tunnel runs only with `WOLTSPACE_PUBLIC_TUNNEL=true` (an older Docker lodge whose `.env` has no such line counts as `true`). With the token and URL set it is the named tunnel; without them it is a quick tunnel, a random public URL.
- **A second check in the lodge**: `woltspace access` makes the lodge itself ask for the Access login on remote requests. `setup.md` sets it up.
