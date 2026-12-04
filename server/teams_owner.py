"""Verify a Lodge Teams owner through the configured Cloudflare Access app."""

import os
import re
from functools import lru_cache

import jwt

TEAM_SLUG = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
DNS_OWNER_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}")


def configured_host() -> str:
    host = os.getenv("WOLTSPACE_TEAMS_OWNER_HOST", "").strip().lower()
    return host if DNS_OWNER_HOST.fullmatch(host) and not host.endswith(".localhost") else ""


@lru_cache(maxsize=4)
def _access_keys(issuer):
    return jwt.PyJWKClient(issuer + "/cdn-cgi/access/certs", timeout=3)


def allowed(headers, tunnel_mode, *, owner_host: str, write: bool = False) -> bool:
    if not owner_host or tunnel_mode != "named" or headers.get("host", "").lower() != owner_host:
        return False
    origin = headers.get("origin")
    if (write or origin is not None) and origin != f"https://{owner_host}":
        return False
    if headers.get("sec-fetch-site", "same-origin") != "same-origin":
        return False
    token = headers.get("Cf-Access-Jwt-Assertion", "")
    if not token or len(token) > 16384:
        return False
    team = os.getenv("WOLTSPACE_TEAMS_ACCESS_TEAM", "").strip()
    audience = os.getenv("WOLTSPACE_TEAMS_ACCESS_AUD", "").strip()
    owner = os.getenv("WOLTSPACE_TEAMS_ACCESS_OWNER_EMAIL", "").strip()
    if not TEAM_SLUG.fullmatch(team) or not audience or not owner:
        return False

    issuer = f"https://{team}.cloudflareaccess.com"
    try:
        key = _access_keys(issuer).get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=audience,
            issuer=issuer,
            options={"require": ["exp", "iss", "aud", "sub", "email"]},
        )
    except (jwt.PyJWTError, ValueError):
        return False
    email = claims["email"]
    return isinstance(email, str) and email.casefold() == owner.casefold()
