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

    def _list(self, path: str) -> list[dict]:
        found, page, pages = [], 1, 1
        while page <= pages:
            body = self._call("GET", path, params={"page": page, "per_page": 50})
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

    def policies(self, app: dict) -> list[dict]:
        return self._list(f"/apps/{quote(str(app.get('id')), safe='')}/policies")


def rule_entry(rule: object) -> str | None:
    """A policy rule as `sam@example.com` or `@example.com`; None for any other kind of rule."""
    match rule:
        case {"email": {"email": str(email)}} if len(rule) == 1:
            return email
        case {"email_domain": {"domain": str(domain)}} if len(rule) == 1:
            return "@" + domain
    return None


def sole_email(policies: list[dict]) -> str:
    """The one email these policies let in, or "" when it is not exactly one (several, a domain, everyone)."""
    let_in = {rule_entry(rule) for policy in policies if policy.get("decision") != "deny"
              for rule in policy.get("include") or [None]}
    only = let_in.pop() if len(let_in) == 1 else None
    return only if only and not only.startswith("@") else ""
