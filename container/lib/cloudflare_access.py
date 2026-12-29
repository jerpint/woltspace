"""The lodge's Cloudflare Access logins, through Cloudflare's API: one place for `woltspace access setup`
and for sharing an app.

The token is read in this process from the environment or `.env`, never from a command line, and no error
carries it: they hold Cloudflare's own code and message.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

import access_settings
from transcription_settings import read_env_key

API = "https://api.cloudflare.com/client/v4"
POLICIES = "Access: Apps and Policies"
GUEST_POLICY = "woltspace-guests"  # the only policy the lodge ever writes
ORGANIZATION = "Access: Organizations, Identity Providers, and Groups"


class CloudflareError(RuntimeError):
    """Cloudflare did not do what was asked."""


class NotReady(CloudflareError):
    """Something the owner has to put right first; the message names it."""


class CloudflareAccess:
    transport: httpx.BaseTransport | None = None  # tests answer here instead of Cloudflare

    def __init__(self, wolts_dir: Path):
        found = {key: read_env_key(wolts_dir, key).strip() for key in
                 ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_TUNNEL_URL")}
        if missing := [key for key, value in found.items() if not value]:
            raise NotReady(f"{', '.join(missing)} not set in the lodge's .env (cloudflare skill, setup)")
        self.hostname = (urlsplit(found["CLOUDFLARE_TUNNEL_URL"]).hostname or "").lower()
        self.domain = self.hostname.partition(".")[2]
        if not self.domain:
            raise NotReady("CLOUDFLARE_TUNNEL_URL is not an address like https://lodge.example.com")
        self._base = f"{API}/accounts/{quote(found['CLOUDFLARE_ACCOUNT_ID'], safe='')}/access"
        self._headers = {"Authorization": f"Bearer {found['CLOUDFLARE_API_TOKEN']}"}

    def _call(self, method: str, path: str, needs: str = POLICIES, **kwargs) -> dict:
        try:
            with httpx.Client(transport=self.transport, timeout=10) as client:
                answer = client.request(method, self._base + path, headers=self._headers, **kwargs)
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:  # ValueError: a token no header can hold
            raise CloudflareError(f"Cloudflare could not be reached ({type(exc).__name__})") from None
        try:
            body = answer.json()
        except ValueError:
            body = {}
        body = body if isinstance(body, dict) else {}
        if answer.is_success and body.get("success"):
            return body
        said = "; ".join(f"{e.get('code')} {e.get('message')}" for e in body.get("errors") or []
                         if isinstance(e, dict))[:300] or f"HTTP {answer.status_code}"
        if answer.status_code in (401, 403):
            raise NotReady(f"Cloudflare refused the API token ({said}). It needs the account permission "
                           f"\"{needs}: {'Read' if method == 'GET' else 'Edit'}\"")
        raise CloudflareError(f"Cloudflare answered: {said}")

    def _list(self, path: str, needs: str = POLICIES) -> list[dict]:
        found, page, pages = [], 1, 1
        while page <= pages:
            body = self._call("GET", path, needs, params={"page": page, "per_page": 50})
            found += [item for item in body.get("result") or [] if isinstance(item, dict)]
            pages, page = min((body.get("result_info") or {}).get("total_pages") or 1, 40), page + 1
        return found

    def team_domain(self) -> str:
        result = self._call("GET", "/organizations", ORGANIZATION).get("result") or {}
        return str(result.get("auth_domain") or "")

    def team_domain_seen(self) -> str:
        """The team as the Lodge's own login page names it, asked like any visitor (no token), or ""."""
        try:
            with httpx.Client(transport=self.transport, timeout=10, follow_redirects=False) as client:
                sent_to = urlsplit(client.get(f"https://{self.hostname}/").headers.get("location", ""))
            named = (sent_to.hostname or "") if sent_to.scheme == "https" and not sent_to.port else ""
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):
            return ""
        return named if re.fullmatch(access_settings.TEAM_DOMAIN, named) else ""

    def app_for(self, host: str) -> dict | None:
        """The Access application whose address is exactly `host` (`*.example.com` for the apps' one)."""
        def hosts(app: dict) -> set[str]:
            named = [app.get("domain"), *(app.get("self_hosted_domains") or []),
                     *(d.get("uri") for d in app.get("destinations") or [] if isinstance(d, dict))]
            return {str(name).lower().rstrip("/") for name in named if name}

        found = [app for app in self._list("/apps") if host.lower() in hosts(app)]
        if len(found) > 1:
            raise CloudflareError(f"more than one Access application covers {host}; keep one")
        return found[0] if found else None

    def identity_providers(self) -> list[dict] | None:
        """The account's login methods, or None when they cannot be read (a token without that permission)."""
        try:
            return self._list("/identity_providers", ORGANIZATION)
        except CloudflareError:
            return None

    def policies(self, app: dict) -> list[dict]:
        return self._list(self._policies_path(app))

    @staticmethod
    def _policies_path(app: dict) -> str:
        return f"/apps/{quote(str(app.get('id')), safe='')}/policies"

    def sync_guests(self, apps_aud: str, guests: list[str], *, check_login: bool = False) -> bool | None:
        """Make `woltspace-guests <hostname>` on the apps' login let in exactly `guests`, and be gone when
        there are none. Scoped to this lodge's hostname so two lodges on one domain keep their own guests.

        `check_login` first refuses a login no guest can get through. Answers True when that was checked,
        None when it was not asked or the login methods cannot be read."""
        login = self.app_for(f"*.{self.domain}")
        if login is None or login.get("aud") != apps_aud:
            raise NotReady(f"the Access login for *.{self.domain} is not the one in this lodge's access setting. "
                           "Run: woltspace access setup")
        checked = None
        if check_login and guests:
            idps = self.identity_providers()
            if guest_login_blocked(login, idps):
                raise NotReady(_members_only(self.domain, bool(login.get("allowed_idps"))))
            checked = True if idps is not None else None
        policy_name = f"{GUEST_POLICY} {self.hostname}"
        ours = [p for p in self.policies(login) if p.get("name") == policy_name and not p.get("reusable")]
        path = self._policies_path(login)
        if guests:
            rules = [{"email_domain": {"domain": g[1:]}} if g.startswith("@") else {"email": {"email": g}}
                     for g in sorted(guests)]
            policy = {"name": policy_name, "decision": "allow", "include": rules}
            if not ours:
                self._call("POST", path, json=policy)
            elif not _lets_in_exactly(ours[0], guests):
                kept = {"precedence": ours[0]["precedence"]} if ours[0].get("precedence") else {}
                self._call("PUT", f"{path}/{quote(str(ours[0]['id']), safe='')}", json=policy | kept)
        for policy in ours[1 if guests else 0:]:
            self._call("DELETE", f"{path}/{quote(str(policy['id']), safe='')}")
        return checked


def guest_login_blocked(app: dict, idps: list[dict] | None) -> bool:
    """Whether every login method `app` offers takes only members of the Cloudflare account, as in a new
    Zero Trust organization. False whenever that is not certain."""
    allowed = app.get("allowed_idps")
    offered = [p for p in idps or [] if not (isinstance(allowed, list) and allowed) or p.get("id") in allowed]
    return bool(offered) and all(
        p.get("type") == "cloudflare" and isinstance(p.get("config"), dict)
        and p["config"].get("restrict_to_account_members") is True for p in offered)


def _members_only(domain: str, own_methods: bool) -> str:
    also = f"Then allow it in the login methods of the *.{domain} application too. " if own_methods else ""
    return (f"Cloudflare lets only members of its own account sign in to *.{domain}, so a guest cannot get in. "
            "Enable One-time PIN (emailed codes) in the Cloudflare dashboard, which the lodge's token cannot do: "
            "Zero Trust → Integrations → Identity providers (older dashboards: Settings → Authentication → "
            "Login methods). It turns on for every Access application that does not limit its login methods, so "
            f"limit the others first if you want emailed codes on *.{domain} only. {also}Then share again. "
            "Teammates who are members wait for this too. Step by step: docs/share-an-app.md")


def rule_entry(rule: object) -> str | None:
    """A policy rule as `sam@example.com` or `@example.com`; None for any other kind of rule."""
    match rule:
        case {"email": {"email": str(email)}} if len(rule) == 1:
            return email
        case {"email_domain": {"domain": str(domain)}} if len(rule) == 1:
            return "@" + domain
    return None


def _lets_in_exactly(policy: dict, guests: list[str]) -> bool:
    let_in = [rule_entry(rule) or "" for rule in policy.get("include") or []]
    return (policy.get("decision") == "allow" and not policy.get("require") and not policy.get("exclude")
            and {entry.lower() for entry in let_in} == set(guests))


def not_let_in(policies: list[dict], guests: list[str]) -> list[str]:
    """The guests on the lodge's lists that no allow policy names: they are stopped at Cloudflare."""
    rules = [rule for policy in policies if policy.get("decision") == "allow" for rule in policy.get("include") or []]
    if {"everyone": {}} in rules:
        return []
    let_in = {(rule_entry(rule) or "").lower() for rule in rules}
    return [g for g in guests if g not in let_in and "@" + g.rpartition("@")[2] not in let_in]


def opens_to_everyone(policies: list[dict]) -> bool:
    """No sign-in at all: a bypass for everyone. An allow policy for everyone still asks for one."""
    return any(p.get("decision") == "bypass" and {"everyone": {}} in (p.get("include") or [])
               and not p.get("require") and not p.get("exclude") for p in policies)


def sole_email(policies: list[dict]) -> str:
    """The one email these policies let in, or "" when it is not exactly one (several, a domain, everyone)."""
    let_in = {rule_entry(rule) for policy in policies if policy.get("decision") != "deny"
              for rule in policy.get("include") or [None]}
    only = let_in.pop() if len(let_in) == 1 else None
    return only if only and not only.startswith("@") else ""
