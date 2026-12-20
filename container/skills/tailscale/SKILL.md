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
"$TS" serve status --json | python3 -c '
import json, sys
port = sys.argv[1]
try:
    d = json.loads(sys.stdin.read() or "{}")
except ValueError:
    print("UNKNOWN"); sys.exit()
funnel = {k for k, v in (d.get("AllowFunnel") or {}).items() if v}
public = [
    hp for hp, web in (d.get("Web") or {}).items() if hp in funnel
    for h in (web.get("Handlers") or {}).values()
    if (h.get("Proxy") or "").rstrip("/").endswith(":" + port)
]
print("PUBLIC " + " ".join(public) if public else ("FUNNEL-ELSEWHERE" if funnel else "PRIVATE"))
' "$PORT"
```

- `PRIVATE`: carry on.
- `PUBLIC ...` or `UNKNOWN`: stop. Tell the owner the lodge is (or may be)
  public through Tailscale Funnel at those addresses, and change nothing. Only
  the owner decides to turn that Funnel off.
- `FUNNEL-ELSEWHERE`: a Funnel serves something else, not the lodge. Carry on,
  and mention it to the owner.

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
key = b"WOLTSPACE_ALLOWED_HOSTS="
data = open(path, "rb").read() if os.path.exists(path) else b""
lines = data.splitlines(keepends=True)
hits = [i for i, l in enumerate(lines) if l.lstrip().startswith(key) or l.lstrip().startswith(b"export " + key)]
if len(hits) > 1:
    sys.exit("stop: WOLTSPACE_ALLOWED_HOSTS is set more than once; ask the owner")
if hits:
    line = lines[hits[0]]
    body = line.rstrip(b"\r\n")
    end = line[len(body):]
    value = body.split(b"=", 1)[1]
    if not re.fullmatch(rb"[A-Za-z0-9.:,-]*", value):
        sys.exit("stop: the line has quotes, comments or spaces; ask the owner to edit it")
    names = [n for n in value.decode().split(",") if n]
    if name in names:
        print("already there"); sys.exit()
    lines[hits[0]] = key + ",".join(names + [name]).encode() + end
else:
    if lines and not lines[-1].endswith((b"\n", b"\r")):
        lines[-1] += b"\n"
    lines.append(key + name.encode() + b"\n")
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
- "Serve is not enabled on your tailnet" with a link: send the owner that link
  to enable Serve, then run the command again.

Never add `--funnel`, and never run `tailscale funnel`.

## 6. The owner restarts the lodge

Run the step 3 check again first. Anything but `PRIVATE` or `FUNNEL-ELSEWHERE`:
stop and tell the owner before they restart.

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
- Apps are not covered: they still go through Cloudflare or their own port.

## Turning it off

1. `"$TS" serve --https=443 off` (or `--https=8443`, whichever was used).
2. Remove the name from `WOLTSPACE_ALLOWED_HOSTS` with the same care as step 4.
   Remove the line if no name is left.
3. Ask the owner to restart the lodge.
