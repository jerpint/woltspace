# Named Tunnel Setup

Guide the human through setting up a named Cloudflare Tunnel with Access auth for their lodge. Step by step, one at a time.

A new lodge has no tunnel unless its owner asked for one at setup. With `WOLTSPACE_PUBLIC_TUNNEL=true` and nothing else it uses a free quick tunnel, a random public URL that changes on every restart. This sub-doc sets up a permanent URL on the user's own domain, with a login at Cloudflare's edge.

**This is idempotent** — safe to run again. If things are already configured, validate and skip.

> **Secrets stay off command lines.** Every user on the machine can read a
> running command's arguments with `ps`. So the API token reaches curl as a
> config file (`-K <(printf ...)`, `printf` is a shell builtin) and never as
> `-H "Authorization: Bearer ..."`. Keep it that way in any call you add.

## Step 0: Check existing config

```bash
source "$WOLTSPACE_WOLTS_DIR/.env"
echo "CLOUDFLARE_TUNNEL_TOKEN=${CLOUDFLARE_TUNNEL_TOKEN:+SET}"
echo "CLOUDFLARE_TUNNEL_URL=${CLOUDFLARE_TUNNEL_URL:-NOT SET}"
echo "WOLTSPACE_PUBLIC_TUNNEL=${WOLTSPACE_PUBLIC_TUNNEL:-NOT SET}"
```

**If both `CLOUDFLARE_` values are set**, a tunnel was created (Step 4). That does not mean it has a login. Test that first:

```bash
curl -s -o /dev/null -w "%{http_code} %{redirect_url}\n" "$CLOUDFLARE_TUNNEL_URL"
```

Only a `302` to an address on `cloudflareaccess.com` proves the login.

- **Anything else:** there is no working login. If `WOLTSPACE_PUBLIC_TUNNEL` is not `false`, the lodge may be open to anyone: tell the human, set it to `false` and have the lodge restarted. Then go to Step 5.
- **The login works, `WOLTSPACE_PUBLIC_TUNNEL` is not `true`:** go to Step 7.
- **The login works and it is `true`:** check that the tunnel runs with `ps aux | grep "cloudflared tunnel run" | grep -v grep`. If it does, tell the human and stop. If not, it starts with the lodge's next restart.

## Step 1: Domain on Cloudflare

The user needs a domain managed by Cloudflare DNS (free plan). Ask:

> Do you have a domain on Cloudflare already? If not, you'll need one.
>
> **If you have a domain elsewhere** (Namecheap, GoDaddy, etc.):
> 1. Sign up at [cloudflare.com](https://cloudflare.com) (free)
> 2. Add your domain — Cloudflare auto-imports your existing DNS records
> 3. **Verify the imported records match your current DNS** — especially A/CNAME for any existing sites
> 4. Change nameservers at your registrar to Cloudflare's (they'll tell you which ones)
> 5. Wait for propagation: `dig NS yourdomain.com +short` should show `*.ns.cloudflare.com`
>
> Existing sites (Vercel, GitHub Pages, etc.) keep working — Cloudflare just proxies the same DNS records.

Wait for the human to confirm their domain is on Cloudflare before continuing.

## Step 2: Create a Cloudflare API token

Tell the human:

> Go to [dash.cloudflare.com/profile/api-tokens](https://dash.cloudflare.com/profile/api-tokens) → **Create Token** → **Custom Token**
>
> Permissions needed:
> - **Account / Cloudflare Tunnel: Edit**
> - **Zone / DNS: Edit** (scoped to your domain)
> - **Account / Access: Apps and Policies: Edit** (for the login in Step 5)
> - **Account / Access: Organizations, Identity Providers, and Groups: Read** (so `woltspace access setup` can read your team's name)
>
> Also grab your **Account ID** and **Zone ID** from the Cloudflare dashboard → your domain → Overview page (right sidebar).

Wait for all three values. Add them to the shared `.env` (`$WOLTSPACE_WOLTS_DIR/.env`):

```
CLOUDFLARE_API_TOKEN=<token>
CLOUDFLARE_ACCOUNT_ID=<account_id>
CLOUDFLARE_ZONE_ID=<zone_id>
```

Verify the token works:

```bash
source "$WOLTSPACE_WOLTS_DIR/.env"
curl -s "https://api.cloudflare.com/client/v4/user/tokens/verify" \
  -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN") | python3 -c "
import json,sys; r=json.load(sys.stdin)
print('token OK' if r.get('success') else f'token FAILED: {r}')
"
```

## Step 3: Choose a subdomain

Ask the human what subdomain they want for their lodge. For example, if their domain is `example.com`:

> What subdomain do you want for your lodge? e.g. `lodge.example.com`, `my.example.com`

This will NOT affect their root domain or any existing subdomains.

## Step 4: Create the tunnel

Run the following API calls. Replace `<subdomain>` and `<domain>` with the user's choices.

```bash
source "$WOLTSPACE_WOLTS_DIR/.env"

# Create the tunnel
TUNNEL_RESULT=$(curl -s -X POST \
  "https://api.cloudflare.com/client/v4/accounts/$CLOUDFLARE_ACCOUNT_ID/cfd_tunnel" \
  -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN") \
  -H "Content-Type: application/json" \
  --data @<(printf '{"name": "woltspace-lodge", "tunnel_secret": "%s"}' "$(openssl rand -base64 32)"))

TUNNEL_ID=$(echo "$TUNNEL_RESULT" | python3 -c "import json,sys; print(json.load(sys.stdin)['result']['id'])")
TUNNEL_TOKEN=$(echo "$TUNNEL_RESULT" | python3 -c "import json,sys; print(json.load(sys.stdin)['result']['token'])")

echo "Tunnel ID: $TUNNEL_ID"
# Never print the token: it would land in this session's transcript.
# Write it straight to .env from the same shell.
printf 'CLOUDFLARE_TUNNEL_TOKEN=%s\n' "$TUNNEL_TOKEN" >> "$WOLTSPACE_WOLTS_DIR/.env"
echo "Token saved to .env (${#TUNNEL_TOKEN} chars)"
```

Configure the tunnel ingress:

```bash
curl -s -X PUT \
  "https://api.cloudflare.com/client/v4/accounts/$CLOUDFLARE_ACCOUNT_ID/cfd_tunnel/$TUNNEL_ID/configurations" \
  -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN") \
  -H "Content-Type: application/json" \
  --data "{
    \"config\": {
      \"ingress\": [
        {\"hostname\": \"<subdomain>.<domain>\", \"service\": \"http://localhost:7777\"},
        {\"service\": \"http_status:404\"}
      ]
    }
  }"
```

Create the DNS CNAME record:

```bash
curl -s -X POST \
  "https://api.cloudflare.com/client/v4/zones/$CLOUDFLARE_ZONE_ID/dns_records" \
  -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN") \
  -H "Content-Type: application/json" \
  --data "{
    \"type\": \"CNAME\",
    \"name\": \"<subdomain>\",
    \"content\": \"$TUNNEL_ID.cfargotunnel.com\",
    \"proxied\": true
  }"
```

The token is already in `.env` (written above). Add the tunnel URL next to it:

```
CLOUDFLARE_TUNNEL_URL=https://<subdomain>.<domain>
```

## Step 5: Set up Access auth

Do this before the tunnel runs, in Step 7 or at the lodge's next restart. Without it, anyone with the address can use the lodge and its terminal.

This adds a login at Cloudflare's edge — unauthenticated requests never reach the lodge.

**How people sign in there.** A new Zero Trust organization offers one login method, "Cloudflare", and only to members of the Cloudflare account. That is enough for an owner who signs in with their Cloudflare account's email. Emailed codes, which guests need, are a second method, **One-time PIN**, and it is off until the human turns it on in the [Cloudflare dashboard](https://dash.cloudflare.com/): **Zero Trust → Integrations → Identity providers → Add new identity provider → One-time PIN** (older dashboards: **Settings → Authentication → Login methods**). You cannot do it for them: the token from Step 2 only reads login methods, and Cloudflare answers 403 when it tries to add one.

> **One-time PIN turns on for every Access application whose login methods are not limited**, the Lodge's own included. The policies still decide who gets in. To have emailed codes on `*.<domain>` only, first limit the other applications to their chosen login method (**Zero Trust → Access → Applications → the application → Login methods**), then turn it on.

Ask the human for their email address, then:

```bash
source "$WOLTSPACE_WOLTS_DIR/.env"

# Create Access application
APP_RESULT=$(curl -s -X POST \
  "https://api.cloudflare.com/client/v4/accounts/$CLOUDFLARE_ACCOUNT_ID/access/apps" \
  -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN") \
  -H "Content-Type: application/json" \
  --data "{
    \"name\": \"woltspace-lodge\",
    \"domain\": \"<subdomain>.<domain>\",
    \"type\": \"self_hosted\",
    \"session_duration\": \"24h\"
  }")

APP_ID=$(echo "$APP_RESULT" | python3 -c "import json,sys; print(json.load(sys.stdin)['result']['id'])")

# Create policy allowing the user's email
curl -s -X POST \
  "https://api.cloudflare.com/client/v4/accounts/$CLOUDFLARE_ACCOUNT_ID/access/apps/$APP_ID/policies" \
  -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN") \
  -H "Content-Type: application/json" \
  --data "{
    \"name\": \"allow-owner\",
    \"decision\": \"allow\",
    \"precedence\": 1,
    \"include\": [{\"email\": {\"email\": \"<user-email>\"}}]
  }"
```

Then make the lodge check the same login itself, so a paused or mis-scoped Access rule never opens it (works with the lodge stopped; the running lodge picks it up on the next request):

```bash
# Reads the team, the login and the owner's email from Cloudflare. --now: the tunnel
# is not up yet, so there is no sign-in to wait for.
woltspace access setup --now
woltspace access show   # the block as saved; on the host, `woltspace doctor` also reports remote-access
```

From then on a remote request without the owner's Access token gets 403 (websockets close 1008); `localhost` keeps working. `woltspace access clear` undoes it; it refuses while an app has guests, because without the setting they could reach the whole Lodge.

**On a lodge that is already open**, run `woltspace access setup` without `--now`. The setting is then on trial for 10 minutes beside the old one: the human opens the Lodge and signs in, and that sign-in puts it in force. Until then nothing changes, so a wrong value locks nobody out. If the login lets in several emails or a whole domain, the command changes nothing and asks for `--owner-email`: ask the human which email they sign in with. `woltspace access set` takes the values by hand.

**Locked out** (the human signs in at Cloudflare and still gets a 403): run `woltspace access setup --owner-email "<the email they sign in with>"` from any session, for example one they reach over Telegram or Slack, and ask them to open the Lodge again within 10 minutes. If it still refuses, `woltspace access show` says which email signed in and which one the setting has. **Ask your human whether that address is theirs, and change the setting only after a yes.** It can be anyone Cloudflare let through, and whoever the setting names can open the whole Lodge.

To add more users later, see `add-access.md` (or load the woltspace cloudflare skill again and pick "add a person"). More identity providers (GitHub, Google) can be added from **Cloudflare Zero Trust → Access → Applications**.

## Step 6: Enable app subdomains (optional)

If the user wants public apps to be served at `{app-name}.{domain}` (e.g. `corework.woltspace.com`), set up wildcard subdomain routing. This is a one-time addition to the named tunnel.

> **One lodge per domain for `*`:** a `*` wildcard DNS record can point to only one tunnel, so it can serve only one lodge per domain. A second lodge on the same domain needs individual per-app DNS + tunnel ingress rules instead of `*` (or its own domain), and should **reuse the existing `*.<domain>` Access login** — creating a second `*.<domain>` Access application causes sharing to refuse.

**1. Add wildcard Access policy first** (before opening any route — without this, app subdomains are open to anyone as soon as DNS and ingress are live):

```bash
APP_RESULT=$(curl -s -X POST \
  "https://api.cloudflare.com/client/v4/accounts/$CLOUDFLARE_ACCOUNT_ID/access/apps" \
  -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN") \
  -H "Content-Type: application/json" \
  --data "{
    \"name\": \"woltspace-apps\",
    \"domain\": \"*.<domain>\",
    \"type\": \"self_hosted\",
    \"session_duration\": \"24h\"
  }")

APP_ID=$(echo "$APP_RESULT" | python3 -c "import json,sys; print(json.load(sys.stdin)['result']['id'])")

curl -s -X POST \
  "https://api.cloudflare.com/client/v4/accounts/$CLOUDFLARE_ACCOUNT_ID/access/apps/$APP_ID/policies" \
  -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN") \
  -H "Content-Type: application/json" \
  --data "{
    \"name\": \"allow-owner\",
    \"decision\": \"allow\",
    \"include\": [{\"email\": {\"email\": \"<user-email>\"}}]
  }"
```

**2. Add wildcard ingress rule.** This replaces the full tunnel config — include ALL existing rules plus the wildcard. The wildcard must come AFTER specific hostnames (first match wins):

```bash
curl -s -X PUT \
  "https://api.cloudflare.com/client/v4/accounts/$CLOUDFLARE_ACCOUNT_ID/cfd_tunnel/$TUNNEL_ID/configurations" \
  -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN") \
  -H "Content-Type: application/json" \
  --data "{
    \"config\": {
      \"ingress\": [
        {\"hostname\": \"<subdomain>.<domain>\", \"service\": \"http://localhost:7777\"},
        {\"hostname\": \"*.<domain>\", \"service\": \"http://localhost:7777\"},
        {\"service\": \"http_status:404\"}
      ]
    }
  }"
```

**3. Add wildcard DNS:**

```bash
curl -s -X POST \
  "https://api.cloudflare.com/client/v4/zones/$CLOUDFLARE_ZONE_ID/dns_records" \
  -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN") \
  -H "Content-Type: application/json" \
  --data "{
    \"type\": \"CNAME\",
    \"name\": \"*\",
    \"content\": \"$TUNNEL_ID.cfargotunnel.com\",
    \"proxied\": true
  }"
```

The auth cookie is scoped to `.{domain}`, so logging in once (at the lodge or any app) covers all subdomains. After this, every app has its own address, `{app-name}.{domain}`, and `woltspace app access <app>` says who can open it there. This login also stands in front of an app with a public link: visitors have to sign in.

To share one private app with a person or a whole domain (no `"public": true`), let the lodge check the apps login too, then name the guests:

```bash
woltspace access setup --now   # again: now it finds the apps login too. Is the Lodge already open? Leave --now out.
woltspace app share <app> --to friend@example.com   # or --to @example.org, --revoke <entry>, --list
```

`app share` lets the guest in at Cloudflare as well, then prints the link to send. It keeps one policy of its own on the apps login, `woltspace-guests <lodge-host>` (e.g. `woltspace-guests your-lodge.example.com`), with the guests of all apps on that lodge, and touches no other. It needs the access setting in force and a token with **Access: Apps and Policies: Edit**; without them it shares nothing and says what is missing. `--revoke` closes the lodge first, so the guest is out even if Cloudflare fails. An owner who keeps Cloudflare's rules by hand adds `--lodge-only`.

Guests need a login method they can use, usually One-time PIN (Step 5). While `*.<domain>` offers only the login for members of the Cloudflare account, `app share` invites nobody and says what to turn on. A token without **Access: Organizations, Identity Providers, and Groups: Read** still shares, but cannot check this: the command then says so, and the human has to look in the dashboard. The guide to give your human: `$WOLTSPACE_DIR/docs/share-an-app.md`.

The app receives the verified login as an `X-Woltspace-Verified-Email` header only when the lodge let the request in by its Access token (not for public apps, local hosts, or the owner's cookie handoff); a header of that name sent by the browser is always removed.

See `$WOLTSPACE_DIR/docs/wildcard-subdomain-setup.md` for full details and troubleshooting.

## Step 7: Test the tunnel

Only after Step 5: this puts the lodge on its public address. Start the named tunnel manually to verify:

```bash
source "$WOLTSPACE_WOLTS_DIR/.env"
# TUNNEL_TOKEN in the environment, not --token: a command line is visible
# to every user on the machine (ps).
TUNNEL_TOKEN="$CLOUDFLARE_TUNNEL_TOKEN" cloudflared tunnel run &
sleep 3
curl -s -o /dev/null -w "%{http_code} %{redirect_url}\n" "https://<subdomain>.<domain>"
```

Only a `302` to an address on `cloudflareaccess.com` proves the login. A `403` proves nothing: while `WOLTSPACE_PUBLIC_TUNNEL` is `false`, the lodge does not know its public address and gives everyone a `403`, login or not. On any other answer stop the test tunnel at once, redo Step 5, then test again.

Tell the human to visit the URL in their browser. They'll see a login page: sign in with Cloudflare, or with an emailed code if One-time PIN is on (Step 5). After it they get `untrusted request host`. That is right for now: the lodge lets them in after the restart below.

Then stop the test tunnel. Only if the test gave that `302`, set `WOLTSPACE_PUBLIC_TUNNEL=true` in `$WOLTSPACE_WOLTS_DIR/.env` (many lodges have `false` there). Until then it stays `false`. The lodge uses the named tunnel from its next restart. A value exported in the shell that starts the lodge wins over the file.

After that restart, run the same `curl` again. It must give the same `302`. If it does not, set `WOLTSPACE_PUBLIC_TUNNEL=false` and restart at once: the lodge may be open to anyone. If it does, the human can log in and see the lodge.

## Step 8: Verify rollback works

Explain to the human how to revert:

> To turn remote access off: set `WOLTSPACE_PUBLIC_TUNNEL=false` in `.env` and restart. Do not just remove `CLOUDFLARE_TUNNEL_TOKEN` and `CLOUDFLARE_TUNNEL_URL`: with the tunnel still on, the lodge would open a quick tunnel, a public URL with no login.
>
> `localhost:7777` always works regardless of tunnel configuration.

## Troubleshooting

- **DNS_PROBE_FINISHED_NXDOMAIN** — nameserver propagation isn't complete yet. Check `dig NS <domain> @8.8.8.8 +short` — it should show Cloudflare nameservers. If it still shows your old registrar, wait.
- **"Authentication error" on API calls** — token missing required permissions. Edit at cloudflare.com/profile/api-tokens.
- **Tunnel starts but site doesn't load** — verify ingress config: `curl -s "https://api.cloudflare.com/client/v4/accounts/$CLOUDFLARE_ACCOUNT_ID/cfd_tunnel/$TUNNEL_ID/configurations" -K <(printf 'header = "Authorization: Bearer %s"\n' "$CLOUDFLARE_API_TOKEN")`
- **Access login page doesn't appear** — Access app might not be created, or domain doesn't match. Check Zero Trust → Access → Applications.
- **"This site can't be reached" after DNS propagated** — tunnel process might not be running. Check `ps aux | grep cloudflared`.
- **Local DNS cache** — flush with `sudo dscacheutil -flushcache && sudo killall -HUP mDNSResponder` (macOS) or try `dig <subdomain>.<domain> @8.8.8.8` to bypass cache.
