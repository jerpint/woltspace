# Reach your lodge over Tailscale

Cloudflare is one way to open the Lodge on your phone. Tailscale is another: your
lodge stays off the public internet, and only devices signed in to your tailnet
can reach it. Your tailnet login is the access check, so there is no Cloudflare
Access to set up.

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
   tailscale status --json | grep DNSName
   # "DNSName": "my-mac.tail1234.ts.net."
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
  ignored. Every name you add is treated like `localhost`, so add only names that
  reach the lodge through a network you trust.
- Apps are not covered yet: the lodge routes apps by subdomain, and a tailnet
  gives each machine one name.
