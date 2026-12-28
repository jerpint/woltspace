"""Who can open an app, what stands in the way, and the command that puts it right: the words of
`woltspace app access`. It reads what the lodge's API answers and changes nothing."""

from __future__ import annotations

import socket
import threading
import time

SETUP = "woltspace access setup"
DNS_TIMEOUT = 1.5  # one overall limit across all lookups so a slow resolver never stalls the CLI


def dns_host(app: dict) -> str | None:
    """The named-tunnel hostname to check in DNS, or None when Cloudflare is off or there is no named tunnel."""
    if app["cloudflare"] is False or not app["cloudflare_on"] or not app["tunnel_domain"]:
        return None
    return f"{app['name']}.{app['tunnel_domain']}"


def _lookup_host(host: str) -> bool | None:
    """False only when DNS says the name does not exist (EAI_NONAME); True if it resolves; None otherwise."""
    try:
        socket.getaddrinfo(host, None)
        return True
    except socket.gaierror as exc:
        return False if exc.errno == socket.EAI_NONAME else None
    except OSError:
        return None


def check_dns(hosts: list[str | None], *, timeout: float | None = None) -> dict[str, bool | None]:
    """Check hostnames in parallel under one overall time limit; slow or failed lookups return None."""
    unique = list(dict.fromkeys(h for h in hosts if h))
    if not unique:
        return {}
    budget = DNS_TIMEOUT if timeout is None else timeout
    results: dict[str, bool | None] = {}
    lock, done, sem = threading.Lock(), threading.Event(), threading.Semaphore(8)
    remaining = len(unique)
    deadline = time.monotonic() + budget

    def worker(host: str) -> None:
        nonlocal remaining
        res: bool | None = None
        if sem.acquire(timeout=max(0.0, deadline - time.monotonic())):
            try:
                if time.monotonic() < deadline:
                    res = _lookup_host(host)
            finally:
                sem.release()
        with lock:
            results[host] = res
            remaining -= 1
            if remaining == 0:
                done.set()

    for host in unique:
        threading.Thread(target=worker, args=(host,), daemon=True).start()
    done.wait(budget)
    with lock:
        return {h: results.get(h) for h in unique}


def who(app: dict) -> str:
    """Who can open the app now, in the words the Lodge uses too."""
    if app["sharing"]:
        said = "Public"
    elif not app["cloudflare_on"]:  # its own switch, or a lodge without a Cloudflare address
        return "Tailscale" if app["tailnet_on"] else "Local only"
    else:
        said = "Shared" if app["shares"] else "Private"
    return said + " + Tailscale" if app["tailnet_on"] else said


def lodge_blockers(lodge: dict) -> list[tuple[str, str]]:
    """(what is wrong, what to do) for every app alike; `lodge` is `GET /tunnel` or an app's entry."""
    if not lodge["tunnel_domain"]:
        return [("the lodge has no Cloudflare address of its own: apps open only on this computer, or over Tailscale",
                 "only if the owner wants more: the tailscale skill or the cloudflare skill sets it up")]
    if why := {
        "unset": "the lodge does not check who signs in: apps open from the Lodge only, and nobody can be invited",
        "expired": "nobody signed in to confirm the access setting in time: nobody can be invited yet",
        "invalid": "the access setting is broken: the lodge refuses everyone who is not at this computer",
    }.get(lodge["access_status"]):
        return [(why, f"{SETUP}, then the owner opens the Lodge and signs in")]
    if lodge["access_status"] == "pending":
        return [("the access setting waits for the owner's sign-in: nobody can be invited yet",
                 "the owner opens the Lodge at its Cloudflare address and signs in (woltspace access show)")]
    if not lodge["access_ready"]:
        return [("the lodge does not know the apps' login: apps open from the Lodge only, and nobody can be invited",
                 f"the cloudflare skill, setup, step 6; then {SETUP}")]
    return []


def app_blockers(app: dict, cloudflare: dict | None = None, *, dns_ok: bool | None = None) -> list[tuple[str, str]]:
    """The same for one app. `cloudflare` is what Cloudflare itself says, when it was asked."""
    name, found = app["name"], []
    if not app["running"]:
        found.append(("the app is not running", f"woltspace app start {name}"))
    if app["cloudflare"] is False:
        found.append(("the app is off at Cloudflare, by its own switch", f"woltspace app access {name} --cloudflare"))
    elif app["tunnel_domain"] and not app["cloudflare_on"]:
        found.append(("this lodge is a restored copy, which shares no app", "make it the machine's lodge first"))
    host = dns_host(app)
    if host and dns_ok is False:
        found.append((f"no web address yet ({host} is not in DNS)", "the cloudflare skill, setup, step 6"))
    if app["public"] and not app["sharing_enabled"]:
        found.append(("the app is marked public, but public links are off in this lodge",
                      "ask the owner first; then WOLTSPACE_SHARING_ENABLED=true in the lodge's .env and a restart"))
    if not cloudflare or app["cloudflare"] is False:
        return found
    login = cloudflare["login"]
    if app["sharing"]:
        if login and not cloudflare["open"]:
            found.append((f"Cloudflare asks visitors of the public link to sign in (the login for {login})",
                          "tell the owner. Inviting people by email works; a link for everyone needs a Bypass policy "
                          "for this app's address at Cloudflare"))
    elif cloudflare["error"] or not app["access_ready"]:
        pass  # not asked, or the lodge's own part comes first: `lodge_blockers`
    elif not login:
        found.append(("no Cloudflare login covers the app's own address: it opens from the Lodge only",
                      f"the cloudflare skill, setup, step 6; then {SETUP}"))
    elif not cloudflare["checked"]:
        found.append((f"the lodge does not check the login for {login}: people sign in there and are still refused",
                      SETUP if login.startswith("*.") else
                      f"remove that login at Cloudflare, so that the one for all apps counts; then invite people with "
                      f"woltspace app share {name} --to <email>"))
    elif cloudflare["missing"]:
        found.append((f"on the lodge's list, but not let in at Cloudflare: {', '.join(cloudflare['missing'])}",
                      f"woltspace app share {name} --sync"))
    return found


def links(app: dict, lodge: dict, port: int, *, dns_ok: bool | None = None) -> list[str]:
    """The addresses that work for whoever may open the app, best first."""
    name, found = app["name"], []
    if not (dns_host(app) and dns_ok is False):
        if app["sharing"]:
            found.append(app["tunnel_url"])
        elif app["cloudflare_on"] and app["access_ready"]:
            found.append(app["app_url"])
        elif app["cloudflare_on"] and app["access_status"] != "invalid":
            found.append(f"{lodge['url'].rstrip('/')}/app/{name}/ (the owner, signed in to the Lodge)")
    if app["tailnet_on"]:
        found += [f"https://{host}:{app['configured_port']}/ (Tailscale, once `tailscale serve` has that port)"
                  for host in lodge["private_names"]]
    return [*filter(None, found), f"http://{name}.localhost:{port}/ (this computer)"]


def new_app(lodge: dict) -> str:
    """What to tell the owner before an app is made."""
    if not lodge["tunnel_domain"]:
        return "It will open only on this computer. Want it on your phone too?"
    if lodge["access_status"] != "ok":
        return ("Whoever can open your Lodge will be able to open it, from there. Your sign-in isn't confirmed yet, so "
                "nobody can be invited. Shall we finish setup first?")
    if not lodge.get("access_ready"):
        return ("Only you will be able to open it, from your Lodge. To open it at its own address or invite people, one "
                "setup step is left. Shall we do it first?")
    return "Only you will be able to open it, on this computer and at its Cloudflare address, until you invite someone."
