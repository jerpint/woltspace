# Woltspace 0.6.8

Python **0.6.8** is a patch on the 0.6 line. The separately distributed
**@woltspace/tui remains at 0.6.0**; no npm release is required.

A lodge on 0.6.x moves with a plain `woltspace update`. lodge.db is not
changed, and an existing lodge keeps every setting it has. Everything new
here is off until you turn it on. Coming from 0.6.4 or earlier? Read the
[0.6.5 notes](https://github.com/jerpint/woltspace/releases/tag/v0.6.5)
first: that release moved the Lodge to the lodge's own address.

## Apps on your tailnet

- **Open an app on your phone through Tailscale, next to Cloudflare or
  without it.** A lodge already on a private name (`WOLTSPACE_ALLOWED_HOSTS`,
  0.6.7) can now serve an app there, at the app's own port:
  `https://my-mac.tail1234.ts.net:4006`. Each app has its own switch, off by
  default and separate from sharing over Cloudflare, so an app can be on one,
  both or neither. Turn it on with `POST /apps/<name>/tailnet`, add one
  `tailscale serve` rule for the app's port, or ask a wolt: the `tailscale`
  skill has the steps. Guide: `docs/tailscale.md` (#819).
- **Good to know.** Everyone on your tailnet reaches the whole lodge and every
  app you turn on, with no login. Apps on one name share cookies, so turn on
  only apps you trust with each other's. A port with no app turned on answers
  404, never the lodge.

## A second lock on a tunnelled lodge

- **The lodge can check the Cloudflare Access login itself.** Until now the
  Access rule in front of the tunnel was the only lock: a paused or wrongly
  scoped rule opened the lodge. After `woltspace access set`, a remote request
  without the owner's valid Access token gets 403. Local use (`localhost`, the
  CLI, crons, connectors) and a private name such as Tailscale need no token.
  Without the setting nothing changes, and `woltspace doctor` warns when a
  tunnel runs without it. The Cloudflare setup skill has the step (#813).
- **Share a private app with chosen people.**
  `woltspace app share notes --to friend@example.com` (or `--to @example.org`)
  lets those people open `notes.<your domain>` and nothing else; `--revoke`
  takes it back and `--list` shows who has access. The lodge checks each
  guest's Access login on every request and tells the app who is calling in
  an `X-Woltspace-Verified-Email` header that a browser cannot forge. This
  works on the Cloudflare address only, and needs `woltspace access set` with
  `--apps-aud` (#814).

## The Lodge

- **A fresh lodge says hello.** Home used to be an empty page until the first
  chat. It now shows a welcome card for the lodge's starter wolt with a
  **Say hi** button that starts its first session. Say hi and **Make the
  wolt** each get a real chat that survives a reload, and opening a wolt that
  only has a running session joins that session instead of a blank draft
  (#818).

## Upgrade notes

- Native and container lodges: nothing to do. `woltspace update` is enough.
- If your lodge is served on a private name at a port other than 443, 8443,
  10000 or the lodge's own port, add that address as `name:port` to
  `WOLTSPACE_ALLOWED_HOSTS`, or it answers 404 after the update.
- With `WOLTSPACE_TEAMS_OWNER_HOST` set, the Teams composer on the primary
  host now gets 403, like the room and settings routes already did.
- The `pyjwt` requirement moves to 2.15.1; `woltspace update` installs it.
- Going back to 0.6.7 changes no data. A `tailnet` line left in an app's
  `woltspace.json` is ignored there.
