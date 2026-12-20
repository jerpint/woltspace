# Woltspace 0.6.7

Python **0.6.7** is a patch on the 0.6 line. The separately distributed
**@woltspace/tui remains at 0.6.0**; no npm release is required.

A lodge on 0.6.x moves with a plain `woltspace update`. lodge.db is not
changed, and an existing lodge keeps every setting it has. Coming from 0.6.4
or earlier? Read the
[0.6.5 notes](https://github.com/jerpint/woltspace/releases/tag/v0.6.5)
first: that release moved the Lodge to the lodge's own address.

## Reach the Lodge over Tailscale

- **Open the Lodge on your phone through your tailnet, without Cloudflare.**
  A new `WOLTSPACE_ALLOWED_HOSTS` setting in the lodge's `.env` lists exact
  extra names the lodge answers to, such as `my-mac.tail1234.ts.net`. Names
  under `localhost` or your apps' domain are refused, so an app's address
  always stays the app's. Guide: `docs/tailscale.md` (#810).
- **Or ask a wolt.** The new `tailscale` platform skill checks Tailscale,
  adds the name, serves the lodge to your tailnet only (never Funnel), stops
  if anything already makes the lodge public, and asks you for one restart.

## Safer by default

- **The terminal library ships with Woltspace.** The live terminal used to
  load xterm from a public CDN; it now loads from the lodge itself, and also
  works offline (#809).
- **Private apps stay private on a named tunnel.** An app that is not shared
  (`public: false`), or any app while sharing is off, is no longer reachable
  at `<app>.<your domain>`. Opening it from the Lodge still works. Stop
  sharing now also works for apps shared over a named tunnel (#808).
- **File routes stay inside their folders.** A stopped app's files, sites and
  platform files are served through one check, and dotfiles such as an app's
  `.env` are never served (#805).
- **Unused `/tools` routes are gone**, including one that ran a shell command
  (#803).
- **The public quick tunnel is off unless asked for.** New lodges write
  `WOLTSPACE_PUBLIC_TUNNEL=false`, and a server started without the launcher
  never opens one. Existing 0.6 lodges keep their current behaviour (#804).
- **Container lodges listen on 127.0.0.1 by default**, like native lodges and
  Desktop. Set `WOLTSPACE_PUBLISH_HOST=0.0.0.0` in the launching shell to keep
  LAN or Tailscale-IP access (#807).
- **A container's `.env` can no longer turn sudo back on** or reach the
  container's root startup: the data folder's `.env` is read only after the
  container drops to its normal user (#802).
- **Refused requests are logged.** When the lodge refuses a request for an
  unknown host name, it logs the name, the path and Cloudflare's request ids,
  at most once a minute per name (#806).

## The Lodge

- **Voice notes show only real sound.** The recorder's bars follow the
  microphone, warn after 3 seconds of silence ("Is your mic muted?"), and ask
  before sending a silent note. A sent note's bubble shows its real loudness
  (#812).

## Upgrade notes

- Native lodges: nothing to do.
- Container lodges: the port moves to `127.0.0.1` on the next recreate
  (`./woltspace rebuild`, or `stop` then `start`). Set
  `WOLTSPACE_PUBLISH_HOST=0.0.0.0` in the launching shell if you reached it
  from another machine by IP. Cloudflare Tunnel access is unaffected.
- If you bookmarked a private app at `<app>.<your domain>`, open it once from
  the Lodge; a lodge restart signs you out of private app hosts.
- Going back to 0.6.6 needs no step.
