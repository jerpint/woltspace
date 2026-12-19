---
name: tailscale
description: Put the owner's lodge on their phone over Tailscale instead of Cloudflare, or take it off again. Checks Tailscale, adds this machine's tailnet name to the lodge, serves it to the tailnet only, and sends the owner the link. Use when the owner asks to reach the lodge from a phone or another device with Tailscale.
user_invocable: true
---

# Lodge over Tailscale

The owner wants the Lodge on their phone without Cloudflare. Tailscale gives the
lodge computer a private name like `my-mac.tail1234.ts.net` that only devices
signed in to the owner's tailnet can reach. You set it up. The owner installs
Tailscale, maybe clicks one link, and restarts the lodge once.

The full guide for people is `docs/tailscale.md` under `install_root` (from
`woltspace paths`). This skill is idempotent: a step already done is checked
and skipped.

## Rules

- **Serve, never Funnel.** `tailscale funnel` puts the lodge on the public
  internet with no login in front. Never run it, and never suggest it.
- **Never restart the lodge yourself.** Ask the owner to restart it (step 5).
- **The `.env` holds secrets.** Change only the `WOLTSPACE_ALLOWED_HOSTS` line.
  Never print, read out or copy the other lines.
- Add exact names only: this machine's tailnet name, nothing else. Never add a
  wildcard, and never add a name the owner did not ask for.

## 1. Where the lodge runs

```bash
woltspace paths
```

Note `wolts_dir`, `endpoint` (its port, usually 7777) and `isolation`.

- `isolation: host` (a native lodge): carry on. Tailscale runs on this machine.
- A container lodge: Tailscale runs on the host, outside your container. You
  cannot run its commands. Give the owner the guide's steps for Docker
  (`-e WOLTSPACE_ALLOWED_HOSTS=...` on the container, then `tailscale serve`
  on the host to the port the container publishes) and stop here.

## 2. Tailscale is installed and signed in

```bash
TS=$(command -v tailscale || ls /Applications/Tailscale.app/Contents/MacOS/Tailscale 2>/dev/null)
"$TS" status --json | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("BackendState"), (d.get("Self") or {}).get("DNSName",""))'
```

- No `TS`: ask the owner to install Tailscale on this computer and on their
  phone (tailscale.com/download), and sign both in to the same tailnet.
- Not `Running`: ask the owner to open Tailscale and sign in.
- `Running` with a name such as `my-mac.tail1234.ts.net.`: drop the final dot.
  That is the lodge's name. An empty name means MagicDNS is off: ask the owner
  to turn on MagicDNS and HTTPS certificates on the DNS page of the Tailscale
  admin console.

## 3. The lodge accepts that name

Add the name to `WOLTSPACE_ALLOWED_HOSTS` in `<wolts_dir>/.env`, keeping any
names already there, without printing the file:

```bash
NAME=my-mac.tail1234.ts.net   # from step 2
ENV_FILE=<wolts_dir>/.env     # from step 1
python3 - "$ENV_FILE" "$NAME" <<'PY'
import os, re, sys
path, name = sys.argv[1], sys.argv[2]
lines = open(path).read().splitlines() if os.path.exists(path) else []
key = "WOLTSPACE_ALLOWED_HOSTS="
old = next((l for l in lines if l.startswith(key)), None)
names = [n for n in re.split(r"[,\s]+", old[len(key):]) if n] if old else []
if name not in names:
    names.append(name)
new = key + ",".join(names)
lines = [new if l.startswith(key) else l for l in lines] if old else lines + [new]
open(path, "w").write("\n".join(lines) + "\n")
os.chmod(path, 0o600)
print("added" if old != new else "already there")
PY
```

It takes effect when the lodge restarts (step 5).

## 4. Serve the lodge to the tailnet

```bash
"$TS" serve status
"$TS" serve --bg --yes <port>      # the port from step 1
```

- If `serve status` already shows `https://<name>` going to that port, skip.
- If port 443 is already served to something else, do not replace it: ask the
  owner, and offer `--https=8443` instead (the link then ends in `:8443`).
- "Serve is not enabled on your tailnet" with a link: send the owner that link
  to enable Serve, then run the command again.

## 5. The owner restarts the lodge

Ask the owner to restart the lodge so it reads the new name. On a native lodge:

```bash
woltspace restart
```

Wait until they say it is back up. Then check from this machine (it is on the
tailnet too):

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://<name>/
```

`200` means it works. `403` means the lodge has not picked up the name yet: it
was not restarted, or the name in `.env` does not match.

## 6. Send the link

Message the owner the link with `notify`: `https://<name>` (with `:8443` if
you used it). Tell them to open it on their phone with Tailscale on, and to add
it to the home screen to use it like an app.

Also tell them:

- Anyone on their tailnet can open the lodge. If they share the tailnet with
  other people, Tailscale ACLs limit who reaches this machine.
- Apps are not covered: they still go through Cloudflare or their own port.

## Turning it off

1. `"$TS" serve --https=443 off` (or `--https=8443`, whichever was used).
2. Remove the name from `WOLTSPACE_ALLOWED_HOSTS` with the same care as step 3.
   Remove the line if no name is left.
3. Ask the owner to restart the lodge.
