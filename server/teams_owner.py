"""Verify a Lodge Teams owner through the configured Cloudflare Access app."""

import os
import re

from . import access

TEAM_SLUG = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
DNS_OWNER_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}")


def configured_host() -> str:
    host = os.getenv("WOLTSPACE_TEAMS_OWNER_HOST", "").strip().lower()
    return host if DNS_OWNER_HOST.fullmatch(host) and not host.endswith(".localhost") else ""


def allowed(headers, tunnel_mode, *, owner_host: str, write: bool = False) -> bool:
    if not owner_host or tunnel_mode != "named" or headers.get("host", "").lower() != owner_host:
        return False
    origin = headers.get("origin")
    if (write or origin is not None) and origin != f"https://{owner_host}":
        return False
    if headers.get("sec-fetch-site", "same-origin") != "same-origin":
        return False
    team = os.getenv("WOLTSPACE_TEAMS_ACCESS_TEAM", "").strip()
    audience = os.getenv("WOLTSPACE_TEAMS_ACCESS_AUD", "").strip()
    owner = os.getenv("WOLTSPACE_TEAMS_ACCESS_OWNER_EMAIL", "").strip()
    if not TEAM_SLUG.fullmatch(team) or not owner:
        return False
    email = access.verified_email(headers.get("Cf-Access-Jwt-Assertion", ""),
                                  team_domain=f"{team}.cloudflareaccess.com", audience=audience)
    return email is not None and email.casefold() == owner.casefold()
