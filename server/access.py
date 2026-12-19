"""Verify a Cloudflare Access token (`Cf-Access-Jwt-Assertion`): who sent this request.

One verifier for the lodge gate, the Teams owner host and shared apps. Blocking (it
may fetch Cloudflare's keys): call it through run_in_threadpool, never on the loop.
"""

from __future__ import annotations

import time

import jwt

MAX_TOKEN = 16384
FETCH_BACKOFF = 10.0  # seconds without a fetch after Cloudflare's keys could not be reached

_clients: dict[str, jwt.PyJWKClient] = {}
_fetch_down_until = 0.0


def _client(issuer: str) -> jwt.PyJWKClient:
    """One key client per issuer: 1 h key cache, an unknown key id refetches at most once a minute."""
    client = _clients.get(issuer)
    if client is None:
        client = _clients.setdefault(issuer, jwt.PyJWKClient(
            issuer + "/cdn-cgi/access/certs", lifespan=3600, cooldown_duration=60, timeout=3))
    return client


def verified_email(token: str, *, team_domain: str, audience: str) -> str | None:
    """The token's email when it is a valid RS256 Access token for this audience, else None."""
    global _fetch_down_until
    if not token or len(token) > MAX_TOKEN or not audience or time.monotonic() < _fetch_down_until:
        return None
    issuer = f"https://{team_domain}"
    try:
        key = _client(issuer).get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token, key, algorithms=["RS256"], audience=audience, issuer=issuer, leeway=30,
            options={"require": ["exp", "iat", "iss", "aud", "sub", "email"]},
        )
    except jwt.PyJWKClientConnectionError:
        _fetch_down_until = time.monotonic() + FETCH_BACKOFF
        return None
    except (jwt.PyJWTError, ValueError):
        return None
    email = claims["email"]
    return email if isinstance(email, str) and email else None
