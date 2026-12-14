"""The Lodge page at the lodge's own address.

The page and its calls are served by the bundled `phone` connector, on a socket
file in the lodge's run folder that only the lodge's user can open. This module
passes a browser's request on to it and streams the answer back.

Who may ask is decided before a request gets here, by the same guard as every
other page of the lodge (the host it was asked at, no cross-site writes) and,
through a tunnel, by the sign-in at its edge. The connector is told where the
request came from (Host, Origin, Sec-Fetch-Site) so it can still refuse what
another site open in the same browser asks for.
"""

from __future__ import annotations

import stat
from pathlib import Path

import httpx
from fastapi import Request
from fastapi.responses import Response, StreamingResponse

from .config import SPACE_DIR

SOCKET = SPACE_DIR / "run" / "connectors" / "phone.page.sock"

# The built page's own files and the things a chat holds. The page's calls
# (/api/...) are routed in app.py, after the lodge's own /api routes.
PAGE_FILES = frozenset({
    "/", "/sw.js", "/sealed.html", "/manifest.webmanifest", "/theme-tokens.json",
    "/icon-180.png", "/icon-192.png", "/icon-512.png", "/room-icon.png",
    "/lodge-embed", "/lodge-embed/",  # the chat a wolt's site page opens in its drawer
})
PAGE_FOLDERS = ("/assets/", "/files/", "/voice/")

_FROM_BROWSER = ("host", "origin", "sec-fetch-site", "content-type", "content-length")
_HOP_BY_HOP = frozenset({"connection", "keep-alive", "transfer-encoding", "server", "date"})
MAX_BODY = 100_000_000


def running(socket: Path | None = None) -> bool:
    """The connector is up: its socket file is there."""
    try:
        return stat.S_ISSOCK((socket or SOCKET).stat().st_mode)
    except OSError:
        return False


def serves(path: str) -> bool:
    return path in PAGE_FILES or path.startswith(PAGE_FOLDERS)


async def forward(request: Request, socket: Path | None = None) -> Response:
    """Pass one request to the Lodge page's program and stream its answer."""
    headers = {k: v for k, v in request.headers.items() if k in _FROM_BROWSER}
    # A body is passed on only with its length said up front: without one it would be dropped, and the Lodge would
    # get a change with nothing in it. The page always says it; anything else is told so.
    if "content-length" not in headers and (request.method not in ("GET", "HEAD") or "transfer-encoding" in request.headers):
        return Response("a length is required", status_code=411)
    try:
        length = int(headers.get("content-length", 0))
    except ValueError:
        return Response("bad request", status_code=400)
    if length < 0:
        return Response("bad request", status_code=400)
    if length > MAX_BODY:
        return Response("too large", status_code=413)
    target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    client = httpx.AsyncClient(
        transport=httpx.AsyncHTTPTransport(uds=str(socket or SOCKET)),
        timeout=httpx.Timeout(60.0, connect=3.0),
    )
    try:
        upstream = await client.send(
            client.build_request(
                request.method, "http://lodge" + target, headers=headers,
                content=request.stream() if "content-length" in headers else None,
            ),
            stream=True,
        )
    except httpx.HTTPError:
        await client.aclose()
        return Response("The Lodge page is not answering.", status_code=502)

    async def body():
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    return StreamingResponse(
        body(), status_code=upstream.status_code,
        headers={k: v for k, v in upstream.headers.items() if k.lower() not in _HOP_BY_HOP},
    )
