# External access

Everything runs on your machine; a Cloudflare Tunnel makes it reachable from anywhere. No ports opened, no server rented - outbound-only from your machine to Cloudflare's edge.

A new lodge is private: no tunnel runs until you set `WOLTSPACE_PUBLIC_TUNNEL=true` (see [environment variables](environment.md)). Put a login in front of the lodge before you turn it on.

## Two flavors of tunnel

- **Quick tunnel** - a random `trycloudflare.com` URL. No Cloudflare account needed, but the URL changes every time the lodge restarts, and there is no login page in front of it.
- **Named tunnel** - a permanent URL on your own domain (`lodge.yourdomain.com`). Survives restarts, reconnects on its own, and unlocks subdomains and auth. Needs a free Cloudflare account and a domain.

## Locking it down

With a named tunnel, **Cloudflare Access** puts a login page in front of your lodge: you allow-list emails, and anyone else is stopped at Cloudflare's edge - unauthenticated requests never reach your machine.

## Apps on subdomains

Public apps get their own subdomains (`myapp.yourdomain.com`) through the same tunnel via a wildcard DNS record - share an app without sharing your lodge.

[Wildcard subdomain setup](wildcard-subdomain-setup.md) has the steps for apps. For the tunnel and the login, any wolt can drive the setup for you: ask it about the `woltspace-cloudflare` skill.

To reach the lodge only from your own devices, with no public address, use [Tailscale](tailscale.md) instead.
