"""HTTP routes for page selection chat (server/page_chat_routes.py).

No SQL here; all persistence and validation live in container/lib/page_chat.py.
Every response sets Cache-Control: no-store.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
from collections import deque
from collections.abc import Set as AbstractSet
from urllib.parse import urlparse, urlsplit

import inbox
import page_chat
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import teams_owner
from . import tunnel as tunnel_mgr
from .config import WOLTS_DIR

router = APIRouter(prefix="/api/page-chat")
TOKEN_HEADER = "X-Woltspace-Inbox-Token"

_MAX_BODY = 64 * 1024
_RATE_LIMIT = 10
_RATE_WINDOW = 60.0
_rate_lock = threading.Lock()
_rate_buckets: dict[str, deque[float]] = {}

_HTTP = {
    "page_chat_unavailable": 404,
    "same_origin_required": 403,
    "owner_only": 403,
    "forbidden": 403,
    "reader_invalid": 401,
    "invalid": 400,
    "unsupported_media_type": 415,
    "too_large": 413,
    "unknown_wolt": 404,
    "thread_not_found": 404,
    "conflict": 409,
    "thread_full": 409,
    "rate_limited": 429,
    "store_busy": 503,
    "store_failed": 503,
}


def _json(payload: dict, *, status_code: int = 200, headers: dict[str, str] | None = None) -> JSONResponse:
    hdrs = {"Cache-Control": "no-store"}
    if headers:
        hdrs.update(headers)
    return JSONResponse(payload, status_code=status_code, headers=hdrs)


def _error(
    code: str,
    *,
    message: str | None = None,
    headers: dict[str, str] | None = None,
    default_status: int = 400,
) -> JSONResponse:
    body = {"error": code}
    if message:
        body["message"] = message
    return _json(body, status_code=_HTTP.get(code, default_status), headers=headers)


def _available() -> bool:
    return (
        page_chat.enabled(WOLTS_DIR)
        and inbox.enabled(WOLTS_DIR)
        and tunnel_mgr.get_tunnel_mode() in {"off", "named"}
    )


def _teams_owner_hostname() -> str:
    host = teams_owner.configured_host()
    primary = (tunnel_mgr.get_tunnel_hostname() or "").strip().lower().rstrip(".")
    if not host or host == primary:
        return ""
    try:
        current = (urlsplit(tunnel_mgr.get_tunnel_url() or "").hostname or "").lower().rstrip(".")
    except ValueError:
        return ""
    return host if host != current else ""


def _expected_origin(request: Request) -> str | None:
    host = (request.headers.get("host") or "").strip()
    if not host:
        return None
    host_lower = host.lower().rstrip(".")
    tunnel_host = (tunnel_mgr.get_tunnel_hostname() or "").strip().lower().rstrip(".")
    tunnel_url_host = ""
    raw_url = (tunnel_mgr.get_tunnel_url() or "").strip()
    if raw_url:
        parsed = urlparse(raw_url)
        tunnel_url_host = (parsed.netloc or "").lower().rstrip(".")
    owner_host = _teams_owner_hostname()
    if host_lower and host_lower in {tunnel_host, tunnel_url_host, owner_host}:
        scheme = "https"
    else:
        scheme = (request.url.scheme or "http").lower()
    return f"{scheme}://{host}"


def _require_origin(request: Request) -> JSONResponse | None:
    expected = _expected_origin(request)
    if not expected:
        return _error("same_origin_required")
    origins = request.headers.getlist("origin")
    if origins != [expected]:
        return _error("same_origin_required")
    if request.headers.get("sec-fetch-site", "").strip().lower() == "cross-site":
        return _error("same_origin_required")
    return None


async def _read_json(
    request: Request,
    allowed: AbstractSet[str],
    required: AbstractSet[str] = frozenset(),
) -> tuple[dict | None, JSONResponse | None]:
    ct = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if ct != "application/json":
        return None, _error("unsupported_media_type")
    try:
        cl = int(request.headers.get("content-length") or 0)
    except ValueError:
        return None, _error("invalid")
    if cl > _MAX_BODY:
        return None, _error("too_large")
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > _MAX_BODY:
            return None, _error("too_large")
    try:
        data = json.loads(bytes(raw))
    except (ValueError, RecursionError):
        return None, _error("invalid")
    if not isinstance(data, dict):
        return None, _error("invalid")
    keys = set(data.keys())
    if not keys <= allowed or not required <= keys:
        return None, _error("invalid")
    return data, None


def _check_rate_limit(wolt: str) -> int | None:
    """Return Retry-After seconds when over limit, else None."""
    now = time.monotonic()
    cutoff = now - _RATE_WINDOW
    with _rate_lock:
        bucket = _rate_buckets.setdefault(wolt, deque())
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= _RATE_LIMIT:
            return max(1, math.ceil(bucket[0] + _RATE_WINDOW - now))
        bucket.append(now)
    return None


async def _browser_gate(request: Request) -> JSONResponse | None:
    if not _available():
        return _error("page_chat_unavailable")
    if TOKEN_HEADER in request.headers:
        return _error("owner_only")
    err = _require_origin(request)
    if err is not None:
        return err
    if os.getenv("WOLTSPACE_TEAMS_OWNER_HOST", "").strip():
        owner_host = _teams_owner_hostname()
        ok = await run_in_threadpool(
            teams_owner.allowed,
            request.headers,
            tunnel_mgr.get_tunnel_mode(),
            owner_host=owner_host,
            write=True,
        )
        if not ok:
            return _error("forbidden")
    return None


def _map_exc(exc: Exception) -> JSONResponse:
    if isinstance(exc, page_chat.ThreadMissing):
        return _error(exc.code, message=str(exc))
    if isinstance(exc, page_chat.PageChatError):
        return _error(exc.code)
    if isinstance(exc, inbox.Refused):
        return _error(exc.code, default_status=409)
    if isinstance(exc, inbox.InboxError):
        return _error(exc.code, default_status=409)
    raise exc


async def _prepare_browser_write(
    request: Request,
    allowed: AbstractSet[str],
    required: AbstractSet[str],
) -> tuple[dict | None, JSONResponse | None]:
    err = await _browser_gate(request)
    if err is not None:
        return None, err
    data, err = await _read_json(request, allowed, required)
    if err is not None or data is None:
        return None, err or _error("invalid")
    try:
        wolt, _ = page_chat.canonical_page(data["page"])
        page_chat._require_wolt(WOLTS_DIR, wolt)
    except page_chat.PageChatError as exc:
        return None, _map_exc(exc)
    retry_after = _check_rate_limit(wolt)
    if retry_after is not None:
        return None, _error("rate_limited", headers={"Retry-After": str(retry_after)})
    return data, None


@router.post("/state")
async def page_chat_state(request: Request):
    err = await _browser_gate(request)
    if err is not None:
        return err
    data, err = await _read_json(request, {"page", "thread_id", "since", "threads"}, {"page"})
    if err is not None or data is None:
        return err or _error("invalid")
    try:
        result = await run_in_threadpool(
            page_chat.read_state,
            WOLTS_DIR,
            data["page"],
            thread_id=data.get("thread_id"),
            since=data.get("since"),
            threads=data.get("threads", False),
        )
    except (page_chat.PageChatError, inbox.InboxError) as exc:
        return _map_exc(exc)
    return _json(result)


@router.post("/threads")
async def page_chat_create_thread(request: Request):
    data, err = await _prepare_browser_write(
        request, {"page", "quote", "text", "submission_id"}, {"page", "quote", "text", "submission_id"}
    )
    if err is not None or data is None:
        return err or _error("invalid")
    try:
        result = await run_in_threadpool(
            page_chat.create_thread,
            WOLTS_DIR,
            data["page"],
            data["quote"],
            data["text"],
            data["submission_id"],
        )
    except (page_chat.PageChatError, inbox.InboxError) as exc:
        return _map_exc(exc)
    return _json(result)


@router.post("/threads/{thread_id}/messages")
async def page_chat_add_message(thread_id: str, request: Request):
    data, err = await _prepare_browser_write(
        request, {"page", "text", "submission_id"}, {"page", "text", "submission_id"}
    )
    if err is not None or data is None:
        return err or _error("invalid")
    try:
        result = await run_in_threadpool(
            page_chat.add_followup,
            WOLTS_DIR,
            thread_id,
            data["page"],
            data["text"],
            data["submission_id"],
        )
    except (page_chat.PageChatError, inbox.InboxError) as exc:
        return _map_exc(exc)
    return _json(result)


@router.post("/threads/{thread_id}/reply")
async def page_chat_reply(thread_id: str, request: Request):
    if not _available():
        return _error("page_chat_unavailable")
    token = (request.headers.get(TOKEN_HEADER) or "").strip()
    if not token:
        return _error("reader_invalid")
    data, err = await _read_json(request, {"text", "submission_id"}, {"text", "submission_id"})
    if err is not None or data is None:
        return err or _error("invalid")
    try:
        result = await run_in_threadpool(
            page_chat.add_reply,
            WOLTS_DIR,
            token,
            thread_id,
            data["text"],
            data["submission_id"],
        )
    except (page_chat.PageChatError, inbox.InboxError) as exc:
        return _map_exc(exc)
    return _json(result)
