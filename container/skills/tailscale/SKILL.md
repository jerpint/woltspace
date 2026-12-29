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

The full guide for people is `$WOLTSPACE_DIR/docs/tailscale.md`. This skill is idempotent: a step already done is checked
and skipped.

## Rules

- **Serve, never Funnel.** `tailscale funnel` puts the lodge on the public
  internet with no login in front. Never run it, and never suggest it.
- **Never restart the lodge yourself.** Ask the owner to restart it (step 6).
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

## 3. Nothing public points at the lodge

Serve keeps the lodge on the tailnet, but a Funnel someone set up earlier
would make the same lodge public the moment it accepts the new name. A `200`
later cannot tell the two apart, so check first:

```bash
PORT=7777   # the port from step 1
if J=$("$TS" serve status --json); then :; else J=""; fi
printf '%s' "$J" | python3 -c '
import json, sys
from urllib.parse import urlsplit
port = int(sys.argv[1])

def target_port(proxy):
    """The port a Serve handler proxies to, or None if it cannot be read."""
    proxy = (proxy or "").strip()
    if proxy.isdigit():
        return int(proxy)
    try:
        return urlsplit(proxy if "://" in proxy else "//" + proxy).port
    except ValueError:
        return None

raw = sys.stdin.read().strip()
try:
    d = json.loads(raw) if raw else None
except ValueError:
    d = None
if not isinstance(d, dict) or not isinstance(d.get("AllowFunnel") or {}, dict):
    print("UNKNOWN"); sys.exit()
public, unknown, elsewhere = [], [], []
for hp, on in (d.get("AllowFunnel") or {}).items():
    if not on:
        continue
    web = (d.get("Web") or {}).get(hp)
    tcp = ((d.get("TCP") or {}).get(hp.rsplit(":", 1)[-1]) or {}).get("TCPForward")
    if web is None and not tcp:
        unknown.append(hp); continue
    targets = [h.get("Proxy") for h in ((web or {}).get("Handlers") or {}).values() if h.get("Proxy")]
    targets += [tcp] if tcp else []
    ports = [target_port(t) for t in targets]
    if port in ports:
        public.append(hp)
    elif not ports or None in ports:
        unknown.append(hp)
    else:
        elsewhere.append(hp)
if public or unknown:
    print("PUBLIC " + " ".join(public + unknown))
elif elsewhere:
    print("FUNNEL-ELSEWHERE " + " ".join(elsewhere))
else:
    print("PRIVATE")
' "$PORT"
```

- `PRIVATE`: carry on.
- `PUBLIC ...` or `UNKNOWN`: stop. `UNKNOWN` means the status command failed
  or printed something unexpected. Tell the owner the lodge is (or may be)
  public through Tailscale Funnel at those addresses, and change nothing. Only
  the owner decides to turn that Funnel off.
- `FUNNEL-ELSEWHERE ...`: a Funnel serves another port, not the lodge. Carry
  on, and mention those addresses to the owner.

## 4. The lodge accepts that name

Add the name to `WOLTSPACE_ALLOWED_HOSTS` in `<wolts_dir>/.env`, keeping any
names already there, without printing the file. The script changes only that
one line, keeps every other byte, writes a private file next to it and swaps
it in, and stops (changing nothing) on anything it does not understand:

```bash
NAME=my-mac.tail1234.ts.net   # from step 2
ENV_FILE=<wolts_dir>/.env     # from step 1
python3 - "$ENV_FILE" "$NAME" <<'PY'
import os, re, sys, tempfile
path, name = sys.argv[1], sys.argv[2]
key = b"WOLTSPACE_ALLOWED_HOSTS"
data = open(path, "rb").read() if os.path.exists(path) else b""
lines = data.splitlines(keepends=True)
# Any line that might set the key, however it is spaced, is a candidate.
hits = [i for i, l in enumerate(lines) if re.match(rb"\s*(export\s+)?" + key + rb"\s*=", l)]
if len(hits) > 1:
    sys.exit("stop: WOLTSPACE_ALLOWED_HOSTS is set more than once; ask the owner")
if hits:
    line = lines[hits[0]]
    body = line.rstrip(b"\r\n")
    end = line[len(body):]
    # Only the plain form is edited: [export ]KEY=name,name
    m = re.fullmatch(rb"(export )?" + key + rb"=([A-Za-z0-9.:,-]*)", body)
    if not m:
        sys.exit("stop: the line has spaces, quotes or comments; ask the owner to edit it")
    names = [n for n in m.group(2).decode().split(",") if n]
    if name in names:
        print("already there"); sys.exit()
    lines[hits[0]] = (m.group(1) or b"") + key + b"=" + ",".join(names + [name]).encode() + end
else:
    if lines and not lines[-1].endswith((b"\n", b"\r")):
        lines[-1] += b"\n"
    lines.append(key + b"=" + name.encode() + b"\n")
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix=".env.")
with os.fdopen(fd, "wb") as f:
    f.write(b"".join(lines))
os.chmod(tmp, 0o600)
os.replace(tmp, path)
print("added")
PY
```

It takes effect when the lodge restarts (step 6).

## 5. Serve the lodge to the tailnet

```bash
"$TS" serve status
```

- If it already shows `https://<name>` (or `https://<name>:8443`) going to
  `127.0.0.1:<port>`, skip to step 6.
- If `https://<name>` (port 443) is free: `"$TS" serve --bg --yes <port>`.
- If 443 already goes to something else, do not replace it. Check 8443 the same
  way; if it is free, ask the owner and use
  `"$TS" serve --bg --yes --https=8443 <port>` (the link then ends in `:8443`).
  If 8443 is taken too, stop and ask the owner which port to use.
  The lodge answers on its name only at 443, 8443, 10000 and its own port,
  so for any other port also add `<name>:<port>` in step 4 (as `NAME`), or
  that address answers 404.
- "Serve is not enabled on your tailnet" with a link: send the owner that link
  to enable Serve, then run the command again.

Never add `--funnel`, and never run `tailscale funnel`.

## 6. The owner restarts the lodge

Run the step 3 check again first. Anything but `PRIVATE` or
`FUNNEL-ELSEWHERE ...`: stop and tell the owner before they restart.

Then ask the owner to restart the lodge so it reads the new name. On a native
lodge:

```bash
woltspace restart
```

Wait until they say it is back up. Then check the exact link you will send
(with `:8443` if you used it), from this machine (it is on the tailnet too):

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://<name>[:8443]/
```

`200` means the lodge answers on the tailnet. It does not prove privacy: step 3
does that. `403` means the lodge has not picked up the name yet: it was not
restarted, or the name in `.env` does not match.

## 7. Send the link

Message the owner the link with `notify`: `https://<name>` (with `:8443` if
you used it). Tell them to open it on their phone with Tailscale on, and to add
it to the home screen to use it like an app.

Also tell them:

- Anyone on their tailnet can open the lodge. If they share the tailnet with
  other people, Tailscale ACLs limit who reaches this machine.
- Apps are off on the tailnet until they ask for one: see "An app on the
  tailnet" below.

## An app on the tailnet

Use this when the owner asks for an app on Tailscale, by name. The lodge
itself must already be on the tailnet (steps 1 to 7). An app gets no name of
its own there: it answers on the lodge's name at the app's own port, for
example `https://my-mac.tail1234.ts.net:4006`.

Do one app at a time, and only the app the owner named. This is separate
from sharing an app through Cloudflare (`public`); do not change that here.

1. Read the app's port and state. The app must be running:

   ```bash
   woltspace app access <app>      # is it running, and who can open it now?
   curl -s http://localhost:<lodge port>/apps/<app>
   ```

   Use `configured_port` as `<app port>`. Stop and tell the owner if it is
   443, 8443, 10000 or the lodge's port: the app needs another port first.

2. Run the step 3 check. Anything but `PRIVATE` or `FUNNEL-ELSEWHERE ...`:
   stop and tell the owner.

3. Turn the app on in the lodge. This is the switch that decides; without it
   the lodge never passes a request to the app:

   ```bash
   woltspace app access <app> --tailnet
   ```

   If it refuses it says why: the port cannot be used, or this lodge is a restored
   copy. Tell the owner; do not pick another app or port yourself.

4. Serve the app's port to the tailnet, pointing at the **lodge's** port, not
   the app's (for a container lodge: the port the container publishes):

   ```bash
   "$TS" serve status        # is https://<name>:<app port> free?
   "$TS" serve --bg --yes --https=<app port> <lodge port>
   ```

   If that port already goes somewhere else, do not replace it: stop and ask.
   Never add `--funnel`.

5. Run the step 3 check again, then check the link from this machine:

   ```bash
   curl -s -o /dev/null -w '%{http_code}\n' https://<name>:<app port>/
   ```

   The app's own answer (often `200`) means it works. A `404` with "nothing
   is served at this port" means the app is not turned on or the port does
   not match.

6. Send the owner the link with `notify`. Tell them anyone on their tailnet
   can open it, and that apps on one name can see each other's cookies.

To take an app off: `"$TS" serve --https=<app port> off`, then
`woltspace app access <app> --no-tailnet`. The other ways to open an app are one
table in the woltspace apps skill, "Who can open an app".

## Turning it off

1. `"$TS" serve --https=443 off` (or `--https=8443`, whichever was used).
2. Remove the name from `WOLTSPACE_ALLOWED_HOSTS` with the same care as step 4.
   Remove the line if no name is left.
3. Ask the owner to restart the lodge.
