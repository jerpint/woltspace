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
- Apps are not covered yet: the lodge routes apps by subdomain, and a tailnet
  gives each machine one name.
