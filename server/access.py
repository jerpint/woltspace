"""One Cloudflare Access token verifier. Blocking (may fetch keys): call it via run_in_threadpool."""

from __future__ import annotations

import time

import jwt

_clients: dict[str, jwt.PyJWKClient] = {}
_fetch_down_until: dict[str, float] = {}  # per issuer: no fetch for 10 s after its keys could not be reached


def _client(issuer: str) -> jwt.PyJWKClient:
    if issuer not in _clients:
        _clients[issuer] = jwt.PyJWKClient(issuer + "/cdn-cgi/access/certs", lifespan=3600,
                                           cooldown_duration=60, timeout=3)
    return _clients[issuer]


def verified_email(token: str, *, team_domain: str, audience: str) -> str | None:
    """The email of a valid RS256 Access token for this audience, else None."""
    issuer = f"https://{team_domain}"
    if not token or len(token) > 16384 or not audience or time.monotonic() < _fetch_down_until.get(issuer, 0.0):
        return None
    try:
        key = _client(issuer).get_signing_key_from_jwt(token).key
        claims = jwt.decode(token, key, algorithms=["RS256"], audience=audience, issuer=issuer, leeway=30,
                            options={"require": ["exp", "iat", "iss", "aud", "sub", "email"]})
    except jwt.PyJWKClientConnectionError:
        _fetch_down_until[issuer] = time.monotonic() + 10
        return None
    except (jwt.PyJWTError, ValueError):
        return None
    return claims["email"] if isinstance(claims["email"], str) and claims["email"] else None
