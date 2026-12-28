# Reach your lodge over Tailscale

Cloudflare is one way to open the Lodge on your phone. Tailscale is another:
`tailscale serve` adds a private way in that only devices signed in to your
tailnet can reach. Your tailnet login is the access check, so there is no
Cloudflare Access to set up for it.

Turning it on does not close any other way in. A Cloudflare tunnel or a
Tailscale Funnel you already run stays public. Before you start, check what
already reaches the lodge (`tailscale funnel status`, your tunnel settings) and
who is on your tailnet.

## The easy way: ask a wolt

Install Tailscale on the lodge computer and on your phone, sign both in, then
tell any wolt "put my lodge on my phone with Tailscale". It follows the
`tailscale` platform skill: it checks Tailscale, adds this machine's name to the
lodge, serves it to your tailnet, asks you to restart the lodge once, and sends
you the link. "Take the lodge off Tailscale" undoes it.

## Steps

The same thing by hand:

1. Install Tailscale on the computer that runs the lodge and on your phone, and
   sign both in to the same tailnet. Turn on MagicDNS and HTTPS certificates in
   the Tailscale admin console (DNS page).
2. On the lodge computer, find its name:

   ```bash
   tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"])'
   # my-mac.tail1234.ts.net.   (drop the final dot)
   ```

3. Tell the lodge to accept that name. Add one line to the lodge's `.env`
   (in the data root, next to `woltspace.json`):

   ```bash
   WOLTSPACE_ALLOWED_HOSTS=my-mac.tail1234.ts.net
   ```

   With Docker, pass it with `-e WOLTSPACE_ALLOWED_HOSTS=...` instead. Then restart
   the lodge (`woltspace restart`).
4. Serve the lodge to your tailnet:

   ```bash
   tailscale funnel status    # every line should say "(tailnet only)"
   tailscale serve --bg 7777
   ```

   The first time, Tailscale may answer "Serve is not enabled on your tailnet"
   with a link. Open it, enable Serve, and the command finishes by itself.

5. On your phone, open `https://my-mac.tail1234.ts.net`. Add it to the home screen
   if you like.

To stop: `tailscale serve --https=443 off`.

## Good to know

- `tailscale serve` shares with your tailnet only. Do not use `tailscale funnel`
  for the lodge: that puts it on the public internet with no login in front.
- Anyone on your tailnet can open the lodge. If you share the tailnet with other
  people, limit who reaches this machine with Tailscale ACLs.
- `WOLTSPACE_ALLOWED_HOSTS` takes exact names, separated by commas. Wildcards are
  ignored, and so is a name under `localhost` or your apps' domain (it stays an
  app address). Every name you add is treated like `localhost`, so add only names that
  reach the lodge through a network you trust.
- Apps are off on the tailnet until you turn one on: see the next section.

## Apps on your tailnet

A tailnet gives each machine one name, so an app cannot have a name of its
own there. It gets a port instead: the app's own port from its
`woltspace.json`, on the same name as the lodge, for example
`https://my-mac.tail1234.ts.net:4006`.

Apps are off there by default. Each app is turned on by itself, and this
is separate from its Cloudflare switch (`cloudflare`, set with
`POST /apps/<name>/cloudflare`, on for the owner until it is turned off): an
app can be on one, both or neither. With both off it opens on this machine
alone.

The easy way: tell a wolt "put the corework app on Tailscale". By hand, for
an app on port 4006 and a lodge on port 7777:

```bash
curl -X POST http://localhost:7777/apps/corework/tailnet \
  -H 'Content-Type: application/json' -d '{"on": true}'
tailscale serve --bg --https=4006 7777   # the app's port outside, the lodge's port inside
tailscale funnel status                  # every line should say "(tailnet only)"
```

The Serve rule points at the lodge, not at the app: the lodge reads the port
from the address and passes the request to the app. With Docker it points at
the one port the container already publishes, so no extra `-p` is needed.
Opening the app from the Lodge on your tailnet name now goes to this address.
An app that is off on the address you opened the Lodge from answers 403 there
and names the switch: the Lodge on Tailscale never sends you to Cloudflare, nor
the other way round.

To stop: `tailscale serve --https=4006 off`, then the same `curl` with
`{"on": false}`.

- The switch in the lodge is what keeps an app private, not the Serve rule.
  The lodge only passes a request to an app that is turned on and running.
- On your name the lodge itself answers at no port (443), at 8443 and 10000,
  at its own port, and at a port you wrote next to the name in
  `WOLTSPACE_ALLOWED_HOSTS`. Any other port is the app turned on there or
  nothing at all (404), so an app's address never turns into the lodge's.
  If you serve the lodge at another port, write it down:
  `WOLTSPACE_ALLOWED_HOSTS=my-mac.tail1234.ts.net:9443`.
- An app cannot use one of those lodge ports. Two apps turned on with the
  same port are both left off.
- Everything on one name shares cookies, whatever the port. The lodge keeps
  its own cookies away from apps and refuses a page on one port that writes to
  another, but two apps you turn on can see each other's cookies, and an app
  can set a cookie the lodge receives. The lodge trusts no cookie on these
  names. Turn on only apps you trust with that.
- On the tailnet there is no login, so an app is never told who is calling
  there. Sharing an app with named people (`woltspace app share`) works only
  on the Cloudflare address.
- Everyone on your tailnet reaches the whole lodge, not one app. Do not share
  this machine with a guest's tailnet or add a guest to yours. To give a
  guest a single app, share it on the Cloudflare address.
- A lodge restored from a backup serves no app this way while it is still
  marked as a copy, and turning one on is refused until then. Once the copy
  becomes the machine's lodge (`docs/backup.md`), the apps that were on are
  on again.
- An app that is turned on but stopped answers "not running" at its port.
