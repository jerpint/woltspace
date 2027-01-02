"""An upload as the Lodge page sends it: one line of JSON, then the files' bytes.

Tests name an upload the short way, as an address with a query. `as_sent` turns that into what goes over the
wire, where nothing but the path is in the address.
"""

import json
import urllib.parse

UPLOADS = ("/api/files", "/api/voice")


def as_sent(path: str, body, headers: dict | None = None):
    """(path, body) for a POST: an upload named with a query becomes a bare path and a body that says it all."""
    url = urllib.parse.urlsplit(path)
    if (url.path not in UPLOADS or not url.query or not isinstance(body, (bytes, type(None)))
            or (headers or {}).get("Content-Type") == "application/octet-stream"):  # the page's own shape: left as it is
        return path, body
    q = urllib.parse.parse_qs(url.query, keep_blank_values=True)
    about = {k: q[k][0] for k in ("cid", "text", "thread", "session", "page", "quote", "continued_from") if k in q}
    if "group" in q:
        about["group"] = q.get("wolt", [])
    elif "wolt" in q:
        about["wolt"] = q["wolt"][0]
    if "screen" in q:
        try:
            about["screen"] = json.loads(q["screen"][0])
        except ValueError:
            about["screen"] = q["screen"][0]
    if url.path == "/api/voice":
        about["type"] = (headers or {}).get("Content-Type", "")
        if "seconds" in q:
            about["seconds"] = float(q["seconds"][0])
        if "peaks" in q:
            about["peaks"] = [int(p) if p.lstrip("-").isdigit() else p for p in q["peaks"][0].split(",")]
    else:
        about["files"] = [{"name": n, "size": int(s)} for n, s in zip(q.get("name", []), q.get("size", []))]
    return url.path, json.dumps(about).encode() + b"\n" + (body or b"")
