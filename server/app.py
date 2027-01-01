"""Woltspace server — FastAPI replacement for server.js."""

import asyncio
from functools import lru_cache, partial
import json
import logging
import os
import re
import sqlite3
import shutil
import subprocess
import threading
import time
import contextlib
import errno
import hashlib
import hmac
import secrets
import unicodedata
import uuid
from collections.abc import Sequence
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, NamedTuple
from html import escape
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx
from fastapi import Body, FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .config import (
    APP_MIME_TYPES,
    dotenv_env,
    CONTAINER_HOME,
    DEN_REPLY_FOOTER,
    MIME_TYPES,
    PORT,
    APPS_DIR,
    PUBLIC_DIR,
    SITE_DIR,
    SPARKS_DIR,
    STATE_DIR,
    WOLT_DIR,
    WOLT_NAME,
    WOLTS_DIR,
    WOLTSPACE_DIR,
    load_dotenv,
)
from . import tunnel as tunnel_mgr
from .notify import AttachmentError, NoNotificationTarget, send_notification
from .speech import SpeechError
from .sparks import get_spark_with_chain, list_sparks
from .pty_bridge import (
    PtyBridgeError,
    PtyTextDecoder,
    attach_tmux,
)

# Session spawning — shared with bot
import sys as _sys
_sys.path.insert(0, str(WOLTSPACE_DIR / "container" / "lib"))
from creature_types import base_type, creature_emoji, custom_creature_models
from settings_files import (
    SettingsCorruptError,
    edit_json,
    load_json_for_write,
    settings_lock,
    write_text_atomic,
)
from sessions import (
    resume_session, start_session, stop_session,
    deliver_message, resolve_active_session, format_attributed_message,
    format_spawned_prompt,
    wolt_harness, ResumeUnavailable, ResumeFailed, HarnessNotInstalled, InvalidEngine,
    stored_resume_id, recover_resume_id, taken_resume_ids, claim_resume_id,
)
from session_expiry import (
    HOLD_MAX_SECONDS, get_idle_timeout, hold_active, last_use, public_hold, set_idle_timeout,
)
from session_runtime import RuntimeHandle, get_runtime
from session_targets import SessionTarget
from execution_policy import AutoGrantStore, POLICY_VERSION, RECORD_VERSION, default_mode
from runtime_context import RuntimeContext
from harness_auth import auth_source, claude_authenticated
from skills_sync import wolt_skills_delivery
from harnesses import (
    harness_metadata,
    get_default_harness,
    get_default_level,
    set_default_harness,
    set_tier_defaults,
    resolve_harness,
    normalize_harness_name,
    harness_install_problem,
    levels,
    LevelNotOffered,
    policy_flags,
    platform_skill_invoke,
    is_valid_model,
    model_catalog,
    tier_default_model,
    creature_model,
    HARNESSES,
    refresh_model_catalogs,
)
from apps import (
    AppPolicyError,
    WoltspaceApp,
    app_cloudflare_enabled,
    apps_restore,
    discover_apps,
    get_app,
    app_dir,
    has_live_quick_tunnel,
    is_state_sharing,
    app_log_file,
    running_app,
    running_apps,
    share_app,
    start_app,
    stop_app,
    restart_app,
    set_app_cloudflare,
    set_app_keeper,
    set_app_tailnet,
    tailnet_apps,
    unshare_all_apps,
    unshare_app,
)
from sites import ensure_site, site_dir
import connector_broker
import inbox
import team_roster
import wolfcore
import wolt_archive
from site_shell import (inject_lodge_selection, inject_shell, load_site_config, lodge_chat_configured,
                        lodge_chat_switched_off, lodge_chat_wanted, memory_payload,
                        shell_manifest, shell_tags, shell_wanted)
from . import inbox_routes
from .inbox_routes import TOKEN_HEADER, router as inbox_router
from . import access, app_sharing, team_message, team_settings, teams_owner
import access_settings
import app_access
from cloudflare_access import CloudflareError, NotReady
from . import lodge_page
import team_room
from notify_prompt import session_send_reply_instruction
from starlette.concurrency import run_in_threadpool
from .state import (
    bot_log,
    classify_viewport_url,
    get_current_meta,
    get_current_url,
    log_view,
    read_views_history,
    sanitize_session,
    set_current_url,
    onboarding_status,
    apply_default_harness_from_env,
    install_starter_seed,
    select_onboarding_harness,
)

# --- Live reload ---

_livereload_clients: set[WebSocket] = set()

LIVERELOAD_SCRIPT = '<script>(function(){var p=location.protocol==="https:"?"wss:":"ws:";function connect(){var ws=new WebSocket(p+"//"+location.host+"/livereload");ws.onmessage=function(){location.reload()};ws.onclose=function(){setTimeout(connect,3000)}}connect()})()</script>'


async def _broadcast_reload():
    dead = []
    for ws in _livereload_clients:
        try:
            await ws.send_text("reload")
        except Exception:
            dead.append(ws)
    for ws in dead:
        _livereload_clients.discard(ws)


# --- Livereload watchers ---
# Two of them, both running a blocking rust file-watch loop, and neither used to
# be told when to stop:
#
#   * the lodge watcher below is a daemon thread. Interpreter shutdown kills a
#     daemon thread wherever it happens to be — mid-rust-call, here — which the
#     C runtime reports as `FATAL: exception not rethrown` and docker reports as
#     exit 133 instead of 0. It only ever appeared on colonies that had a wolt,
#     because that is when SITE_DIR exists and this thread starts.
#   * the per-connection `awatch` in the site livereload websocket outlives
#     uvicorn's graceful window, because `to_thread` cannot be cancelled: hence
#     `Cancel N running task(s), timeout graceful shutdown exceeded` followed by
#     a CancelledError traceback, and ~3 seconds added to every `docker stop`.
#
# One stop event each, set on shutdown, ends both. `rust_timeout` is how long a
# blocked watch waits before coming up for air to check the flag.
_WATCHER_POLL_MS = 500
_WATCHER_JOIN_TIMEOUT = 2.0
# How long a livereload handler waits for its own watcher to notice the flag
# and finish, before it stops being polite about it.
_WATCHER_SETTLE_S = 2.0

_watcher_stop = threading.Event()
_watcher_threads: list[threading.Thread] = []
_livereload_stops: set[threading.Event] = set()
_livereload_log = logging.getLogger("woltspace.livereload")
# How a watcher that ran into the system's limits says so: mostly as its own error type, with the reason only in the text.
_WATCH_LIMIT = re.compile(r"inotify|watch limit|too many open files|no space left|os error (?:24|28)\b", re.I)


def _watch_failure(exc: Exception) -> str:
    """Why a file watcher stopped, in one line."""
    if (isinstance(exc, OSError) and exc.errno in (errno.EMFILE, errno.ENOSPC)) or _WATCH_LIMIT.search(str(exc)):
        return "no file watchers left (inotify limit)"
    return " ".join(str(exc).split()) or type(exc).__name__


def _start_file_watcher():
    """Watch wolt/site/ for changes and broadcast reload."""
    from watchfiles import watch

    def _watch():
        loop = None
        for _changes in watch(str(SITE_DIR), stop_event=_watcher_stop,
                              rust_timeout=_WATCHER_POLL_MS):
            if loop is None:
                loop = asyncio.get_event_loop()
            loop.call_soon_threadsafe(asyncio.ensure_future, _broadcast_reload())

    if SITE_DIR.exists():
        _watcher_stop.clear()
        t = threading.Thread(target=_watch, daemon=True)
        t.start()
        _watcher_threads.append(t)
        print(f"[livereload] watching {SITE_DIR}")


def signal_watchers_to_stop() -> None:
    """Raise every stop flag. Cheap, non-blocking, safe to call repeatedly."""
    _watcher_stop.set()
    for event in list(_livereload_stops):
        event.set()


def stop_file_watchers(timeout: float = _WATCHER_JOIN_TIMEOUT) -> None:
    """Ask every file watcher to stop, and wait for the threads to actually go.

    Called from the lifespan's shutdown half so the watchers are gone *before*
    uvicorn starts counting down its graceful window — which is what turns a
    noisy 3-second stop into a quiet one.
    """
    signal_watchers_to_stop()
    for thread in _watcher_threads:
        thread.join(timeout=timeout)
    _watcher_threads.clear()


# Digest cron removed — the wolf creature owns all scheduling via wolt/wolf.json.
# See creatures/wolf.py.


# --- Lifespan ---
# jerpint: also this?

@asynccontextmanager
async def lifespan(app: FastAPI):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(apply_default_harness_from_env)
    refresh_model_catalogs()
    apps_restore()
    _start_file_watcher()
    tunnel_mgr.start_tunnel()
    try:
        import inbox_notice
        if inbox.enabled(WOLTS_DIR):
            inbox_notice.start_retry(WOLTS_DIR)
    except Exception as exc:
        print(f"[inbox] outcome retry failed to start: {type(exc).__name__}: {exc}")
    try:  # mail admitted just before a crash still gets its wake
        import inbox_wake
        await asyncio.to_thread(inbox_wake.reconcile, WOLTS_DIR)
    except Exception as exc:
        print(f"[inbox] wake reconcile failed: {type(exc).__name__}: {exc}")
    try:  # a folder for every team, and the folder of a team that is gone archived
        import team_folders
        await asyncio.to_thread(team_folders.reconcile, WOLTS_DIR)
    except Exception as exc:
        print(f"[teams] folder reconcile failed: {type(exc).__name__}: {exc}")
    try:
        import connector_host
        await connector_host.start(WOLTS_DIR)
    except Exception as exc:  # a connector must never keep the lodge from starting
        print(f"[connectors] socket broker not started: {type(exc).__name__}: {exc}")
    print(f"""
  woltspace server (python) · http://localhost:{PORT}
  wolt: {WOLT_NAME}
  browser terminal: embedded Python PTY bridge
  tunnel: {tunnel_mgr.get_tunnel_url() or 'disabled'}
    """)
    yield
    # Stop retries before the connector host goes away.
    try:
        import inbox_notice
        await asyncio.to_thread(inbox_notice.stop_retry, WOLTS_DIR)
    except Exception as exc:
        print(f"[inbox] outcome retry did not stop cleanly: {type(exc).__name__}: {exc}")
    # Watchers first: they are what used to outlive the shutdown window.
    stop_file_watchers()
    try:
        import connector_host
        await connector_host.stop()
    except Exception as exc:
        print(f"[connectors] socket broker did not stop cleanly: {exc}")
    tunnel_mgr.stop_tunnel()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)
app.include_router(inbox_router)  # off unless woltspace.json enables the inbox


@app.get("/health")
async def health():
    from woltspace import __version__ as woltspace_version
    from woltspace.adoption import read_adoption_report
    from woltspace.channel_supervisor import read_connector_report
    from woltspace.layout import RuntimeLayout

    layout = RuntimeLayout.from_env()
    adoption = read_adoption_report(layout)
    return {
        "ok": True,
        # The lodge's own version. The tui reads it to check the minimum
        # woltspace it needs; a lodge too old to report it is treated as 0.5.0.
        "version": woltspace_version,
        "instance_id": os.environ.get("WOLTSPACE_INSTANCE_ID", ""),
        "pid": os.getpid(),
        "wolts_dir": str(WOLTS_DIR),
        "isolation": os.environ.get("WOLTSPACE_ISOLATION", "external"),
        "adoption": adoption,
        "connectors": read_connector_report(layout).get("connectors", []),
        "db": _db_health(adoption),
        "tunnel": tunnel_mgr.tunnel_watch(),
    }


def _db_health(adoption: dict) -> dict:
    """Where lodge.db is, which migrations it has, what was imported into it."""
    import lodge_db
    db = {"path": str(lodge_db.path(WOLTS_DIR)), "schema": [], "imported": {}}
    try:
        conn = lodge_db.connect(WOLTS_DIR, readonly=True)
        try:
            db["schema"] = lodge_db.applied_migrations(conn)
            db["imported"] = lodge_db.imports(conn)
        finally:
            conn.close()
    except sqlite3.Error as exc:
        db["error"] = f"{type(exc).__name__}: {exc}"
    if adoption.get("import_errors"):
        db["import_error"] = adoption["import_errors"]
    return db

# --- Templates & Static ---

TEMPLATES_DIR = WOLTSPACE_DIR / "templates"
STATIC_DIR = PUBLIC_DIR / "static"
LODGE_FACES = WOLTSPACE_DIR / "container" / "connectors" / "phone" / "dist" / "faces.json"  # lodge/scripts/faces.mjs


def sidebar_context(_request: Request) -> dict[str, bool]:
    return {"show_teams_nav": team_roster.discovery_enabled(WOLTS_DIR)}


templates = Jinja2Templates(directory=str(TEMPLATES_DIR), context_processors=[sidebar_context])

# Mount static files (CSS/JS shared across pages)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


_APP_HOST_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]*$")


def _split_host(host_header: str) -> tuple[str, int | None]:
    """Return a normalized hostname and optional port from an HTTP Host value."""
    try:
        parsed = urlsplit(f"//{host_header.strip()}")
        return (parsed.hostname or "").lower().rstrip("."), parsed.port
    except ValueError:
        return "", None


def _teams_owner_hostname() -> str:
    host = teams_owner.configured_host()
    primary = tunnel_mgr.get_tunnel_hostname().lower().rstrip(".")
    if not host or host == primary:
        return ""
    try:
        current = (urlsplit(tunnel_mgr.get_tunnel_url()).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""
    return host if host != current else ""


_EXTRA_HOSTS_KEY = "WOLTSPACE_ALLOWED_HOSTS"


_LABEL = r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
_EXTRA_HOST_RE = re.compile(rf"({_LABEL}(?:\.{_LABEL})*)\.?(?::([0-9]{{1,5}}))?")


@lru_cache(maxsize=8)
def _parse_extra_hosts(raw: str) -> frozenset[str]:
    """Exact host names from a comma or space separated list.

    Each whole entry must be a host name with an optional port; a trailing dot
    and case are ignored. Wildcards, URLs, user info and anything else are
    dropped, never trimmed into a name.
    """
    hosts = set()
    for entry in re.split(r"[,\s]+", raw.lower()):
        match = _EXTRA_HOST_RE.fullmatch(entry)
        if match:
            hosts.add(match.group(1))
    return frozenset(hosts)


def _in_app_namespace(host: str) -> bool:
    """True for names the lodge routes to apps: *.localhost and *.<tunnel domain>."""
    if host == "localhost" or host.endswith(".localhost"):
        return True
    domain = tunnel_mgr.get_tunnel_domain().lower().rstrip(".")
    return bool(domain) and host.endswith(f".{domain}")


def _extra_hostnames() -> frozenset[str]:
    """Names the owner opted in to, e.g. a Tailscale or LAN name for the lodge.

    A name inside an app namespace is refused: it would turn an app's address
    into a lodge address and skip that app's own checks.
    """
    return frozenset(
        h for h in _parse_extra_hosts(os.environ.get(_EXTRA_HOSTS_KEY, ""))
        if not _in_app_namespace(h)
    )


@lru_cache(maxsize=8)
def _parse_extra_host_addresses(raw: str) -> frozenset[tuple[str, int]]:
    """(name, port) for each entry written with a port: addresses of the lodge itself."""
    addresses = set()
    for entry in re.split(r"[,\s]+", raw.lower()):
        match = _EXTRA_HOST_RE.fullmatch(entry)
        if match and match.group(2):
            addresses.add((match.group(1), int(match.group(2))))
    return frozenset(addresses)


def _tailnet_lodge_origin(host: str) -> str | None:
    """The lodge's own address on an opted-in name: the port written beside it, else 443 (left out, as a browser
    does). None for a name that is not there, or is there with two answers: never a guess."""
    if host not in _extra_hostnames():
        return None
    entries = re.split(r"[,\s]+", os.environ.get(_EXTRA_HOSTS_KEY, "").lower())
    ports = {m.group(2) or "" for m in map(_EXTRA_HOST_RE.fullmatch, entries) if m and m.group(1) == host}
    if len(ports) != 1:
        return None
    port = int(ports.pop() or 443)
    return f"https://{host}" if port == 443 else f"https://{host}:{port}"


# An app can answer on an opted-in name at its own port: one name per machine
# is all a private network such as Tailscale gives, so the port tells apps
# apart there. The port in Host is the caller's word, so nothing rests on it
# but the choice of app: only an app the owner turned on (`tailnet` in its
# manifest) is ever reached, and never through a port the lodge itself may be
# served on. 443, 8443 and 10000 are also the only ports Tailscale can make
# public, so no app answers there.
#
# Each port is an origin of its own, and a page keeps its origin (and any
# service worker) after its app is turned off. So the lodge answers on such a
# name only with no port or one of its own ports; every other port is the
# app turned on there, or nothing. An app's origin never becomes the lodge's.
_LODGE_SERVE_PORTS = frozenset({443, 8443, 10000})
_TAILNET_APPS_TTL = 3.0
_tailnet_apps_kept: tuple[float, dict[int, str]] | None = None


def _lodge_addresses() -> frozenset[tuple[str, int]]:
    return _parse_extra_host_addresses(os.environ.get(_EXTRA_HOSTS_KEY, ""))


def _reserved_app_ports() -> frozenset[int]:
    """Ports no app may answer at, on any opted-in name."""
    return _LODGE_SERVE_PORTS | {PORT} | {port for _name, port in _lodge_addresses()}


def _tailnet_apps() -> dict[int, str]:
    """Port -> app turned on for opted-in names, kept for a few seconds."""
    global _tailnet_apps_kept
    kept = _tailnet_apps_kept
    if kept is None or time.monotonic() - kept[0] >= _TAILNET_APPS_TTL:
        kept = _tailnet_apps_kept = (time.monotonic(), tailnet_apps(_reserved_app_ports()))
    return kept[1]


def _tailnet_app_for_port(port: int | None) -> str | None:
    """The app turned on for opted-in names whose manifest port is `port`."""
    if port is None or port in _reserved_app_ports():
        return None
    return _tailnet_apps().get(port)


def _tailnet_app_port(name: str) -> int | None:
    """The port an app answers at on opted-in names, or None when it is off there."""
    return next((port for port, app_name in _tailnet_apps().items() if app_name == name), None)


def _nobodys_port(host_header: str) -> bool:
    """An opted-in name at a port that is neither the lodge's nor a turned-on app's."""
    host, port = _split_host(host_header)
    if not host or host not in _extra_hostnames() or port is None:
        return False
    if port in _LODGE_SERVE_PORTS or port == PORT or (host, port) in _lodge_addresses():
        return False  # the lodge's own address
    return _tailnet_app_for_port(port) is None


def _is_tailnet_app_host(host_header: str) -> bool:
    return _split_host(host_header)[0] in _extra_hostnames()


def _came_through_cloudflare(conn: Request | WebSocket) -> bool:
    # Presence, as in `_local_request`: an empty marker is still a marker.
    return "cf-ray" in conn.headers or "cf-connecting-ip" in conn.headers


def _allowed_http_hostname(hostname: str) -> bool:
    """Allow only the lodge's loopback/tunnel/opted-in names and valid app subdomains."""
    if hostname in {"localhost", "127.0.0.1", "::1"} or hostname and hostname == _teams_owner_hostname():
        return True
    if hostname and hostname in _extra_hostnames():
        return True
    if hostname.endswith(".localhost"):
        return bool(_APP_HOST_RE.fullmatch(hostname.removesuffix(".localhost")))

    tunnel_hostname = tunnel_mgr.get_tunnel_hostname().lower().rstrip(".")
    if tunnel_hostname and hostname == tunnel_hostname:
        return True
    # Quick tunnels have no wildcard app domain, so tunnel.py intentionally
    # does not derive one from configuration. Their exact runtime URL is still
    # a valid lodge host.
    try:
        current_tunnel_hostname = (
            urlsplit(tunnel_mgr.get_tunnel_url()).hostname or ""
        ).lower().rstrip(".")
    except ValueError:
        current_tunnel_hostname = ""
    if current_tunnel_hostname and hostname == current_tunnel_hostname:
        return True
    tunnel_domain = tunnel_mgr.get_tunnel_domain().lower().rstrip(".")
    if tunnel_domain and hostname.endswith(f".{tunnel_domain}"):
        app_name = hostname.removesuffix(f".{tunnel_domain}")
        return bool(_APP_HOST_RE.fullmatch(app_name))
    return False


def _same_http_authority(origin: str, host_header: str) -> bool:
    """Require a browser write's Origin to name the exact request authority."""
    try:
        parsed = urlsplit(origin)
        origin_host = (parsed.hostname or "").lower().rstrip(".")
        origin_port = parsed.port
    except ValueError:
        return False
    request_host, request_port = _split_host(host_header)
    return (
        parsed.scheme in {"http", "https"}
        and origin_host == request_host
        and origin_port == request_port
    )


def _websocket_request_allowed(ws: WebSocket) -> bool:
    """Apply the localhost/tunnel authority boundary before WS acceptance."""
    host_header = ws.headers.get("host") or ""
    hostname, _port = _split_host(host_header)
    if not _allowed_http_hostname(hostname) or _nobodys_port(host_header):
        return False
    origin = ws.headers.get("origin")
    # Browser WebSocket handshakes always carry Origin. Keeping an Origin-less
    # path permits native clients only after their Host passed the allowlist.
    return not origin or _same_http_authority(origin, host_header)


def _lodge_websocket_request_allowed(ws: WebSocket) -> bool:
    host_header = ws.headers.get("host") or ""
    return _websocket_request_allowed(ws) and _extract_app_subdomain(host_header) is None

def _extract_app_subdomain(host_header: str) -> str | None:
    """Extract app name from subdomain hostname, or None if not an app subdomain.

    Matches: corework.localhost, corework.woltspace.com, and an opted-in name
    at the port of an app turned on for it (mac.tailnet.ts.net:4006)
    Excludes: localhost, jerpint.woltspace.com (the lodge itself)
    """
    host, port = _split_host(host_header)
    if host and host == _teams_owner_hostname():
        return None
    if host and host in _extra_hostnames():
        return _tailnet_app_for_port(port)
    if host.endswith(".localhost") and host != "localhost":
        return host.removesuffix(".localhost")
    td = tunnel_mgr.get_tunnel_domain()
    th = tunnel_mgr.get_tunnel_hostname()
    if td and host.endswith(f".{td}") and host != th:
        return host.removesuffix(f".{td}")
    return None


def _local_request(host: str, headers) -> bool:
    """A loopback or opted-in (WOLTSPACE_ALLOWED_HOSTS) Host name Cloudflare did not stamp
    (a tunnel that rewrites Host still sends cf-ray)."""
    return ((host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".localhost")
             or host in _extra_hostnames())
            and "cf-ray" not in headers and "cf-connecting-ip" not in headers)


def _request_channel(host_header: str, headers) -> Literal["local", "tailnet", "cloudflare"]:
    """How a request reached the lodge: this machine, an opted-in name, or Cloudflare. Anything
    Cloudflare stamped is Cloudflare whatever its Host says, and so is any Host not known here."""
    host = _split_host(host_header)[0]
    if not _local_request(host, headers):
        return "cloudflare"
    loopback = host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".localhost")
    return "local" if loopback else "tailnet"


async def _lodge_caller_allowed(host: str, headers: dict) -> bool:
    """Local (`_local_request`) passes; anyone else needs the owner's token once `access` is set
    (unreadable refuses). A setting on trial is looked at first: the owner's sign-in puts it in force,
    also when the one in force locks them out. Anything else about it leaves the decision to `access`."""
    if _local_request(host, headers):
        return True
    token = headers.get("cf-access-jwt-assertion", "")
    path = access_settings.config_path(WOLTS_DIR)
    if token and (trial := access_settings.pending(path)):
        email = await run_in_threadpool(access.verified_email, token, team_domain=trial.settings.team_domain,
                                        audience=trial.settings.lodge_aud)
        if email and await run_in_threadpool(access_settings.signed_in, path, trial, email):
            print("[access] the owner signed in: the new access setting is in force")
            return True
    try:
        settings = access_settings.cached(path)
    except access_settings.AccessInvalid:
        return False
    if settings is None:
        return True  # 0.6.x behaviour; doctor warns
    if not token:
        return False
    email = await run_in_threadpool(
        access.verified_email, token, team_domain=settings.team_domain, audience=settings.lodge_aud)
    return email is not None and email.casefold() == settings.owner_email.casefold()


class LodgeBoundaryMiddleware:
    """Innermost ASGI gate (first code every websocket meets): app-host websockets go to the app
    proxy, the Teams host keeps its own checks, the rest pass `_lodge_caller_allowed` or get 403/1008."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        kind = scope.get("type")
        if kind not in {"http", "websocket"}:
            return await self.inner(scope, receive, send)
        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        host, _port = _split_host(headers.get("host", ""))
        teams_host = bool(host) and host == _teams_owner_hostname()
        if kind == "websocket":
            if teams_host:
                await send({"type": "websocket.close", "code": 1008})
                return
            if _extract_app_subdomain(headers.get("host", "")) is not None:
                original = scope.get("path", "/")
                scope = dict(scope)
                scope["path"] = f"/__woltspace_app_ws__{original}"
                scope["raw_path"] = scope["path"].encode()
                return await self.inner(scope, receive, send)
        if not teams_host and not await _lodge_caller_allowed(host, headers):
            if kind == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await JSONResponse({"error": "lodge access required"}, status_code=403)(scope, receive, send)
            return
        await self.inner(scope, receive, send)


app.add_middleware(LodgeBoundaryMiddleware)


# Owner handoff to a private app on the tunnel domain. The Lodge (behind its own
# access) mints a short ticket for one app; the app's host trades it for a
# host-only cookie for that app. The secret lives in memory: a restart signs the
# owner out of every private app, and they come back through the Lodge.
_APP_OPEN_SECRET = secrets.token_bytes(32)
_APP_OPEN_PARAM = "_woltspace_open"
_APP_OPEN_TTL = 30
_APP_OPEN_SPENT: dict[str, int] = {}
_APP_COOKIE_HTTPS = "__Host-woltspace_app"
_APP_COOKIE_HTTP = "_woltspace_app"
_APP_COOKIE_TTL = 86400
_LODGE_ONLY_COOKIES = {"CF_Authorization", _APP_COOKIE_HTTPS, _APP_COOKIE_HTTP}


def _request_is_https(conn: Request | WebSocket) -> bool:
    forwarded = conn.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return conn.url.scheme in {"https", "wss"} or forwarded == "https"


def _same_app_origin(conn: Request | WebSocket, host_header: str) -> bool:
    origin = conn.headers.get("origin") or ""
    if not origin or not _same_http_authority(origin, host_header):
        return False
    want_scheme = "https" if _request_is_https(conn) else "http"
    return urlsplit(origin).scheme == want_scheme


def _mint_app_token(kind: str, app_name: str, ttl_s: int) -> str:
    exp = int(time.time()) + ttl_s
    nonce = secrets.token_hex(8)
    sig = hmac.new(_APP_OPEN_SECRET, f"{kind}:{app_name}:{exp}:{nonce}".encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{nonce}.{sig}"


def _verify_app_token(token: str | None, kind: str, app_name: str, *, single_use: bool = False) -> bool:
    parts = (token or "").split(".")
    now = int(time.time())
    if len(parts) != 3 or not parts[0].isdigit() or not parts[1]:
        return False
    exp, nonce, sig = int(parts[0]), parts[1], parts[2]
    if exp < now:
        return False
    expected = hmac.new(_APP_OPEN_SECRET, f"{kind}:{app_name}:{exp}:{nonce}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return False
    if single_use:
        for spent_nonce, deadline in list(_APP_OPEN_SPENT.items()):
            if deadline < now:
                _APP_OPEN_SPENT.pop(spent_nonce, None)
        if nonce in _APP_OPEN_SPENT:
            return False
        _APP_OPEN_SPENT[nonce] = exp
    return True


def _has_valid_app_open_cookie(conn: Request | WebSocket, app_name: str) -> bool:
    cookie_name = _APP_COOKIE_HTTPS if _request_is_https(conn) else _APP_COOKIE_HTTP
    return _verify_app_token(conn.cookies.get(cookie_name), "cookie", app_name)


def _query_without_ticket(query: str) -> str:
    return urlencode([(k, v) for k, v in parse_qsl(query, keep_blank_values=True) if k != _APP_OPEN_PARAM])


def _proxy_request_headers(request: Request) -> httpx.Headers:
    """Keep lodge Access credentials on the lodge side of the proxy."""
    forwarded = []
    for name, value in request.headers.items():
        if name in {"host", "cf-access-jwt-assertion", "cf-access-authenticated-user-email",
                    "x-woltspace-verified-email"} or name.startswith("cf-access-client-"):
            continue
        if name == "cookie":
            cookies = [cookie.strip() for cookie in value.split(";")
                       if cookie.strip() and cookie.partition("=")[0].strip() not in _LODGE_ONLY_COOKIES]
            if cookies:
                forwarded.append((name, "; ".join(cookies)))
        else:
            forwarded.append((name, value))
    return httpx.Headers(forwarded)


# Where an app's requests go and who may make them. A page behind the proxy asks many times a
# minute, and finding out reads the app's process, so a found target is kept for a few seconds
# and the look runs off the event loop: no request to one app holds up the rest of the lodge.
# Only a running app is remembered, so an app that has just started is reachable at once; a port
# that refuses the connection is forgotten at once, and so is an app the lodge itself changes
# (start, stop, share, its Cloudflare switch). A woltspace.json edited by hand counts within
# _APP_PORT_TTL.
_APP_PORT_TTL = 3.0


class _AppProxyTarget(NamedTuple):
    port: int | None  # None: not running
    cloudflare_on: bool
    public_shared: bool
    guests: tuple[str, ...]


_app_ports: dict[str, tuple[float, _AppProxyTarget]] = {}
_app_ports_gen = 0


def _evict_app_port(name: str | None = None) -> None:
    """Forget one app's target, or all of them, and any look still under way."""
    global _app_ports_gen
    _app_ports_gen += 1
    if name is None:
        _app_ports.clear()
    else:
        _app_ports.pop(name, None)


async def _proxied_app_target(name: str) -> _AppProxyTarget:
    kept = _app_ports.get(name)
    if kept and time.monotonic() - kept[0] < _APP_PORT_TTL:
        return kept[1]
    import apps

    def look() -> _AppProxyTarget:
        app_obj = get_app(name)
        state = apps.running_app(name)
        guests = tuple(app_sharing.shares(WOLTS_DIR, name))
        port = state["port"] if state else None
        if app_obj is None or not app_cloudflare_enabled(app_obj):
            return _AppProxyTarget(port, cloudflare_on=False, public_shared=False, guests=())
        return _AppProxyTarget(port, cloudflare_on=True,
                               public_shared=apps.is_state_sharing(state, app_obj), guests=guests)

    gen = _app_ports_gen
    target = await asyncio.to_thread(look)
    if gen == _app_ports_gen:  # else the app changed meanwhile, and this answer may predate it
        if target.port is None:
            _app_ports.pop(name, None)
        else:
            _app_ports[name] = (time.monotonic(), target)
    return target


async def _verified_app_caller(conn: Request | WebSocket, guests: Sequence[str]) -> str | None:
    """Verified `apps_aud` token email of the owner or a guest, else None."""
    token = conn.headers.get("cf-access-jwt-assertion", "")
    try:
        settings = access_settings.cached(access_settings.config_path(WOLTS_DIR))
    except access_settings.AccessInvalid:
        return None
    if not token or settings is None or not settings.apps_aud:
        return None
    email = await run_in_threadpool(
        access.verified_email, token, team_domain=settings.team_domain, audience=settings.apps_aud)
    if email and (email.casefold() == settings.owner_email.casefold() or app_sharing.is_shared(email, guests)):
        return email
    return None


def _gate_headers(frame: str) -> dict[str, str]:
    """`frame`: "none", "self", or the one other origin that may frame the card. X-Frame-Options cannot name
    an origin, so it is left out for that one and the CSP decides alone."""
    ancestors = {"none": "'none'", "self": "'self'"}.get(frame, f"'self' {frame}")
    legacy = {"none": "DENY", "self": "SAMEORIGIN"}.get(frame)
    return {"Cache-Control": "no-store", **({"X-Frame-Options": legacy} if legacy else {}),
            "Content-Security-Policy": f"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors {ancestors}"}


def _app_gate_page(title: str, text: str, href: str = "", label: str = "", status: int = 403,
                   frame: str = "none") -> HTMLResponse:
    """The lodge's own card in front of an app, with at most one button. The step onward is always a
    person's click, never a script or a refresh. A refusal may show in the Lodge's own preview pane
    (`frame`), where its button leaves the pane; a card whose button hands out a pass is never framed."""
    title, text = escape(title), escape(text)
    button = f'<a href="{escape(href)}" target="_top">{escape(label)}</a>' if href else ""
    return HTMLResponse(f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  :root {{ color-scheme: dark; }}
  body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; background: #14161a; color: #e6e8eb;
         font: 16px/1.5 system-ui, sans-serif; }}
  main {{ box-sizing: border-box; width: calc(100% - 32px); max-width: 440px; padding: 28px; background: #1d2127;
         border: 1px solid #2b3038; border-radius: 14px; overflow-wrap: anywhere; }}
  small {{ color: #9aa3ad; letter-spacing: .08em; }}
  h1 {{ margin: 8px 0; font-size: 22px; }}
  p {{ margin: 0; color: #b6bdc6; }}
  a {{ display: block; margin-top: 22px; padding: 12px; border-radius: 10px; background: #e6e8eb; color: #14161a;
      font-weight: 600; text-align: center; text-decoration: none; }}
</style>
</head>
<body><main><small>WOLTSPACE LODGE</small><h1>{title}</h1><p>{text}</p>{button}</main></body>
</html>""", status_code=status, headers=_gate_headers(frame))


def _app_host_refused(app_name: str) -> HTMLResponse:
    """The one answer to a caller with no right to `app_name` on the tunnel domain. It is the same for
    an app that is private, off, stopped or not there, so it tells a stranger nothing."""
    lodge_host = tunnel_mgr.get_tunnel_hostname()
    if not re.fullmatch(r"[A-Za-z0-9.-]+", lodge_host):  # it goes into a header
        lodge_host = ""
    return _app_gate_page(
        "Open this app from your Lodge", "Apps here open only for the lodge owner and the people they are shared with.",
        f"https://{lodge_host}/app/{app_name}/" if lodge_host else "", "Open from my Lodge",
        frame=f"https://{lodge_host}" if lodge_host else "none")


def _log_app_refused(conn: Request | WebSocket, host: str, target: _AppProxyTarget) -> None:
    """Why, for the lodge's own log only."""
    why = ("missing or off on Cloudflare" if not target.cloudflare_on else
           "private, and not running" if target.port is None else "private, no pass or allowed sign-in")
    _log_refused_host(conn, host, f"app host ({why})")


@app.middleware("http")
async def subdomain_proxy(request: Request, call_next):
    """Proxy subdomain requests to app ports.

    blog.localhost:7777 → proxy to localhost:{blog's port}
    corework.woltspace.com → proxy to localhost:{corework's port}
    Any *.localhost or *.{tunnel_domain} hostname triggers this.
    """
    host = request.headers.get("host") or ""
    app_name = _extract_app_subdomain(host)
    if app_name:
        try:
            target = await _proxied_app_target(app_name)
            port = target.port
            through_cloudflare = _request_channel(host, request.headers) == "cloudflare"
            verified = None
            if _is_tailnet_app_host(host):
                # Same name, other ports: the lodge and every other app are
                # same-site here, and cookies ignore ports. A page on one port
                # must not write to another, and nothing arrives by Cloudflare.
                if _came_through_cloudflare(request):
                    return JSONResponse({"error": "untrusted request host"}, status_code=403)
                if (request.method.upper() not in _READ_ONLY_HTTP_METHODS
                        and request.headers.get("sec-fetch-site", "").lower() in {"same-site", "cross-site"}):
                    return JSONResponse({"error": "cross-origin request rejected"}, status_code=403)
            if through_cloudflare:
                # On the tunnel domain an unshared app is the owner's only.
                ticket = request.query_params.get(_APP_OPEN_PARAM)
                if (ticket and target.cloudflare_on and request.method == "GET"
                        and _verify_app_token(ticket, "open", app_name, single_use=True)):
                    clean_qs = _query_without_ticket(request.url.query)
                    # One leading slash: "//host/x" or "/\host/x" would send the browser to another site.
                    clean_url = "/" + re.sub(r"^(?:/|\\|%5[cC])+", "", request.url.path) + (f"?{clean_qs}" if clean_qs else "")
                    resp = RedirectResponse(clean_url, status_code=302, headers={"Cache-Control": "no-store"})
                    is_https = _request_is_https(request)
                    resp.set_cookie(
                        key=_APP_COOKIE_HTTPS if is_https else _APP_COOKIE_HTTP,
                        value=_mint_app_token("cookie", app_name, _APP_COOKIE_TTL),
                        max_age=_APP_COOKIE_TTL, path="/", httponly=True, samesite="strict", secure=is_https,
                    )
                    return resp
                allowed = target.public_shared or _has_valid_app_open_cookie(request, app_name)
                if not allowed:
                    verified = await _verified_app_caller(request, target.guests)
                    allowed = verified is not None
                if not allowed or not target.cloudflare_on:
                    _log_app_refused(request, host, target)
                    return _app_host_refused(app_name)
                if (not target.public_shared
                        and request.method.upper() not in _READ_ONLY_HTTP_METHODS
                        and request.headers.get("sec-fetch-site", "").lower() == "same-site"):
                    return JSONResponse({"error": "same-site cross-origin request rejected"}, status_code=403)
            if request.url.path == APP_BUTTON_PATH and request.method in {"GET", "HEAD"}:
                # The lodge's own script on the app's address, after every check above.
                return await _app_button_script(app_name, host, request.headers)
            if port is None:  # after every check above: only a caller who may open the app learns this
                return HTMLResponse(
                    f"<h1>App '{app_name}' is not running</h1>",
                    status_code=503,
                )
            # Build the upstream URL preserving path and query string
            path = request.url.path
            qs = f"?{request.url.query}" if request.url.query else ""
            upstream = f"http://localhost:{port}{path}{qs}"
            # Use a streaming proxy so SSE/chunked responses (like Vite HMR)
            # flow through without buffering the entire response first.
            client = httpx.AsyncClient()
            headers = _proxy_request_headers(request)
            headers["host"] = f"localhost:{port}"
            if verified:
                headers["x-woltspace-verified-email"] = verified
            body = await request.body()
            req = client.build_request(
                method=request.method,
                url=upstream,
                headers=headers,
                content=body,
            )
            resp = await client.send(req, stream=True, follow_redirects=False)
            # Preserve content-length so 206 Partial Content (video Range requests)
            # validate correctly in browsers. transfer-encoding/content-encoding
            # are hop-by-hop and re-added by StreamingResponse.
            excluded = {"transfer-encoding", "content-encoding"}
            resp_headers = {
                k: v for k, v in resp.headers.items()
                if k.lower() not in excluded
            }

            async def stream_body():
                try:
                    async for chunk in resp.aiter_bytes():
                        yield chunk
                finally:
                    await resp.aclose()
                    await client.aclose()

            return StreamingResponse(
                content=stream_body(),
                status_code=resp.status_code,
                headers=resp_headers,
            )
        except httpx.ConnectError:
            _evict_app_port(app_name)
            return HTMLResponse(
                f"<h1>Cannot reach app '{app_name}' on port {port}</h1>",
                status_code=502,
            )
        except Exception as e:
            return HTMLResponse(f"<h1>Proxy error: {e}</h1>", status_code=502)
    return await call_next(request)


# Security boundary for the localhost control plane. Host is checked on every
# request, even when Origin is absent: a DNS-rebinding page sees itself as
# same-origin and browsers therefore omit Origin on its reads. Browser writes
# additionally have to be same-authority and not cross-site. Native CLI and
# connector clients send no browser provenance headers and keep working.
_READ_ONLY_HTTP_METHODS = {"GET", "HEAD", "OPTIONS"}
_OWNER_TEAMS_API_METHODS = {
    "/api/teams/directory": {"GET"},
    "/api/teams/room": {"GET", "POST"},
    "/api/teams/settings": {"GET", "POST"},
    "/api/teams/message": {"POST"},
}



_origin_log = logging.getLogger("woltspace.origin_guard")
_REFUSED_LOG_EVERY = 60.0  # seconds between lines for one refused Host
_REFUSED_HOSTS_MAX = 256  # Hosts tracked at once; the rest share one bucket
_REFUSED_FORGET_AFTER = 3600.0  # a full table drops Hosts quiet this long
_refused_hosts: dict[str, list[float]] = {}  # key -> [last line at, refusals since]


def _log_refused_host(request: Request | WebSocket, host_header: str, what: str = "untrusted request host") -> None:
    """Log a refused Host in full once, then one count per minute while it keeps coming."""
    host = key = host_header[:255]
    now = time.monotonic()
    if key not in _refused_hosts and len(_refused_hosts) >= _REFUSED_HOSTS_MAX:
        for old, (last, _) in list(_refused_hosts.items()):
            if now - last >= _REFUSED_FORGET_AFTER:
                del _refused_hosts[old]
        if len(_refused_hosts) >= _REFUSED_HOSTS_MAX:
            key = "(other hosts)"  # shared rate limit, but the line still names this Host
    seen = _refused_hosts.get(key)
    if seen is not None:
        seen[1] += 1
        if now - seen[0] < _REFUSED_LOG_EVERY:
            return
        repeats, seen[0], seen[1] = int(seen[1]), now, 0
    else:
        repeats = 0
        _refused_hosts[key] = [now, 0]
    _origin_log.warning(
        "refused %s %r (path %r, cf-ray %r, cf-connecting-ip %r, %d more since last line)",
        what, host, request.url.path[:255],
        request.headers.get("cf-ray", "")[:64], request.headers.get("cf-connecting-ip", "")[:64], repeats)


@app.middleware("http")
async def request_origin_guard(request: Request, call_next):
    host_header = request.headers.get("host") or ""
    hostname, _port = _split_host(host_header)
    if hostname and hostname == _teams_owner_hostname():
        path, method = request.url.path, request.method
        if path == "/" and method in {"GET", "HEAD"}:
            return RedirectResponse("/teams", status_code=307)
        shell = method in {"GET", "HEAD"} and (path == "/teams" or path.startswith("/static/"))
        if not shell and method not in _OWNER_TEAMS_API_METHODS.get(path, ()):
            return JSONResponse({"error": "not found"}, status_code=404)
    elif not _allowed_http_hostname(hostname):
        # Say who knocked: a refused Host is how a stray tunnel to this port shows itself.
        _log_refused_host(request, host_header)
        return JSONResponse({"error": "untrusted request host"}, status_code=403)
    elif _nobodys_port(host_header):
        return JSONResponse({"error": "nothing is served at this port"}, status_code=404)

    if request.method.upper() not in _READ_ONLY_HTTP_METHODS:
        if request.headers.get("sec-fetch-site", "").lower() == "cross-site":
            return JSONResponse({"error": "cross-site request rejected"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and not _same_http_authority(origin, host_header):
            return JSONResponse({"error": "cross-origin request rejected"}, status_code=403)

    return await call_next(request)


# Who may use the microphone and camera, and who may frame a page. The Lodge page
# and its embedded chat record voice notes and take photos; a wolt's site page
# frames that chat in its drawer, so it allows them for its own origin too. The
# Lodge page may be framed by nobody; a site page and the chat only by their own
# origin. Every other page of the lodge gets neither device, and only the lodge's
# own origin may frame it, unless the answer already names who may (an app's
# refusal card does). Apps on their own subdomain own their headers.
_DEVICES_SELF = "microphone=(self), camera=(self)"
_DEVICES_MIC = "microphone=(self), camera=()"  # the chat in an app: voice notes, no camera
_DEVICES_NONE = "microphone=(), camera=()"
_FRAMED_BY_SELF = re.compile(r"/wolt/[^/]+/site(?:/.*)?|/lodge-embed/?")
_EMBED = re.compile(r"/lodge-embed/?")


# --- The wolt button in an app ---
#
# An app is on its own address, so it can neither read the Lodge nor frame it. One that opts in
# (`"wolt_button": true` in its woltspace.json) loads APP_BUTTON_PATH from its own address, and the
# button opens /lodge-embed?app=NAME in a frame. Who may frame that chat is worked out here, from the
# lodge's own records, on every request: never from an Origin or Referer header.
APP_BUTTON_PATH = "/__woltspace/button.js"


class _AppFrame(NamedTuple):
    app: WoltspaceApp
    app_origin: str
    lodge_origin: str


def _app_frame(name: str, host_header: str, headers) -> _AppFrame | None:
    """The app and both addresses, when this app may open the Lodge chat on the way this request came; else None.

    Only while it is the owner's alone: public, shared with a guest, or still open through a quick
    tunnel is a no. On an opted-in name (Tailscale) the app and the lodge differ only by port, which is part of
    both origins: the app must be turned on there, and Host only picks the name, never a port."""
    import apps

    if lodge_chat_switched_off() or not lodge_chat_configured(WOLTS_DIR) or not lodge_page.running():
        return None
    app_obj = get_app(name) if _APP_HOST_RE.fullmatch(name) and name == name.lower() else None
    if app_obj is None or app_obj.name != name or not app_obj.wolt_button or app_obj.public:
        return None
    if not (WOLTS_DIR / app_obj.keeper / "wolt" / "wolt.json").is_file():
        return None  # its wolt was archived or removed: a chat with nobody
    state = apps.running_app(name)
    if app_sharing.shares(WOLTS_DIR, name) or is_state_sharing(state, app_obj) or has_live_quick_tunnel(state):
        return None
    channel = _request_channel(host_header, headers)
    if channel == "local":
        port = _split_host(host_header)[1]
        at = f":{port}" if port else ""
        return _AppFrame(app_obj, f"http://{name}.localhost{at}", f"http://localhost{at}")
    if channel == "tailnet":
        host = _split_host(host_header)[0]
        app_port, lodge_origin = _tailnet_app_port(name), _tailnet_lodge_origin(host)
        return _AppFrame(app_obj, f"https://{host}:{app_port}", lodge_origin) if app_port and lodge_origin else None
    domain, hostname = tunnel_mgr.get_tunnel_domain(), tunnel_mgr.get_tunnel_hostname()
    if channel == "cloudflare" and domain and hostname and app_cloudflare_enabled(app_obj):
        return _AppFrame(app_obj, f"https://{name}.{domain}".lower(), f"https://{hostname}".lower())
    return None


async def _embed_app_frame(request: Request) -> _AppFrame | None:
    """The app named by ?app= on one of the lodge's own addresses, if it may open the chat."""
    names = request.query_params.getlist("app")
    if len(names) != 1:
        return None
    host = request.headers.get("host") or ""
    frame = await asyncio.to_thread(_app_frame, names[0], host, request.headers)
    asked = f"//{host}".lower()
    return frame if frame and urlsplit(asked).netloc == urlsplit(frame.lodge_origin).netloc else None


def _wolt_face(name: str) -> dict | None:
    """A wolt as the Lodge draws it, for the wolt button: its creature's pixels and its hat, chosen or from its name
    (lodge/src/hats.ts). None when the built page has no faces: the button then wears the plain beaver."""
    try:
        faces = json.loads(LODGE_FACES.read_text(encoding="utf-8"))
        wolt = json.loads((WOLTS_DIR / name / "wolt" / "wolt.json").read_text(encoding="utf-8"))
        look, hats = wolt.get("look"), {h["id"]: h for h in faces["hats"]}
        chosen = look.get("hat") if isinstance(look, dict) else None
        if not isinstance(chosen, str):
            n = 0
            for c in name:
                n = (n * 31 + ord(c)) & 0xFFFFFFFF
            chosen = list(hats)[n % len(hats)]
        kind = base_type(wolt.get("type") or "raccoon")
        kind = kind if kind in faces["sprites"] else "raccoon"
        return {**faces["sprites"][kind], "at": faces["at"][kind], "hat": hats.get(chosen)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


async def _app_button_script(name: str, host: str, headers) -> Response:
    """app-button.js with this app's settings, or 404: the page then simply has no button."""
    frame = await asyncio.to_thread(_app_frame, name, host, headers)
    if frame is None:
        return PlainTextResponse("no wolt button here", status_code=404, headers={"Cache-Control": "no-store"})
    source = (STATIC_DIR / "wolt-shell" / "app-button.js").read_text(encoding="utf-8")
    settings = json.dumps({"app": name, "lodge": frame.lodge_origin, "wolt": frame.app.keeper,
                           "face": await asyncio.to_thread(_wolt_face, frame.app.keeper)})
    return Response(f"{source}\nwoltButton({settings});\n", media_type="text/javascript",
                    headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@app.get("/api/embed-app")
async def embed_app(request: Request):
    """What the framed chat may trust about the app around it: its address and its wolt. The chat
    asks when it opens and again before each message, and stops itself when the answer is 404. That check is
    the chat's own (it is the lodge's page): /api/messages does not know which app a message came from."""
    frame = await _embed_app_frame(request)
    if frame is None:
        return JSONResponse({"error": "this app can't open the chat"}, status_code=404)
    return JSONResponse({"app": frame.app.name, "origin": frame.app_origin, "wolt": frame.app.keeper},
                        headers={"Cache-Control": "no-store"})


def device_policy(path: str, csp: str | None, app_origin: str | None = None) -> dict[str, str]:
    """The Permissions-Policy (and frame-ancestors, added to any CSP the answer has) for one path.

    `app_origin` is for the chat asked for by an app's wolt button (/lodge-embed?app=NAME): the one
    address that may frame it, or "" when that app may not. It records voice notes there, and gets no camera."""
    devices = _DEVICES_SELF
    if path == "/":
        ancestors = "'none'"
    elif app_origin is not None and _EMBED.fullmatch(path):
        ancestors, devices = app_origin or "'none'", _DEVICES_MIC if app_origin else _DEVICES_NONE
    elif _FRAMED_BY_SELF.fullmatch(path):
        ancestors = "'self'"
    else:
        named = any(d.split()[0].lower() == "frame-ancestors" for d in re.split("[;,]", csp or "") if d.strip())
        return {"Permissions-Policy": _DEVICES_NONE,
                "Content-Security-Policy": csp if named else "; ".join([*([csp] if csp else []), "frame-ancestors 'self'"])}
    kept = [d.strip() for d in (csp or "").split(";") if d.strip() and d.split()[0].lower() != "frame-ancestors"]
    return {"Permissions-Policy": devices,
            "Content-Security-Policy": "; ".join([*kept, f"frame-ancestors {ancestors}"])}


@app.middleware("http")
async def device_policy_headers(request: Request, call_next):
    response = await call_next(request)
    if _extract_app_subdomain(request.headers.get("host") or ""):
        return response
    app_origin = None
    if "app" in request.query_params and _EMBED.fullmatch(request.url.path):
        # The page reads its address as written: spelled another way (/%6Codge-embed) it would draw the whole Lodge.
        as_written = request.scope.get("raw_path") in (None, request.url.path.encode())
        frame = await _embed_app_frame(request) if as_written else None
        app_origin = frame.app_origin if frame else ""
    csp = ", ".join(response.headers.getlist("content-security-policy"))
    for name, value in device_policy(request.url.path, csp, app_origin).items():
        response.headers[name] = value
    return response


@app.options("/{path:path}")
async def options_handler():
    return Response(status_code=204)


# --- Helpers ---

def _shell_quote(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


def _app_not_found(name: str) -> str:
    """Styled 404 page for an app that doesn't exist."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{name} — not found</title>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{
    font-family: 'SF Mono', 'Fira Code', 'Cascadia Code', monospace;
    background: #1a1a1a; color: #c8b89a;
    display: flex; align-items: center; justify-content: center;
    min-height: 100vh; padding: 2rem;
  }}
  .card {{
    max-width: 420px; width: 100%; text-align: center;
    border: 1px solid #3a3a2a; border-radius: 12px;
    padding: 2.5rem 2rem; background: #222218;
  }}
  .emoji {{ font-size: 3rem; margin-bottom: 1rem; }}
  h1 {{ font-size: 1.3rem; color: #e8d8b8; margin-bottom: 0.5rem; }}
  .desc {{ font-size: 0.85rem; color: #8a8060; margin-bottom: 1.5rem; }}
  .hint {{ font-size: 0.75rem; color: #5a5a4a; }}
</style>
</head>
<body>
<div class="card">
  <div class="emoji">🌲</div>
  <h1>{name}</h1>
  <p class="desc">This app doesn't exist yet.</p>
  <p class="hint">Ask your wolt to create it, or check the name.</p>
</div>
</body>
</html>"""


def _app_placeholder(name: str, app_obj: "WoltspaceApp | None" = None) -> str:
    """Styled placeholder page for an app that has no servable content."""
    emoji = app_obj.emoji if app_obj else "📦"
    desc = app_obj.description if app_obj and app_obj.description else "No description yet"
    keeper = app_obj.keeper if app_obj else "unknown"
    start_cmd = app_obj.start if app_obj and app_obj.start else None
    status = "Press start to start your app" if start_cmd else "No start command configured"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{name} — off</title>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{
    font-family: 'SF Mono', 'Fira Code', 'Cascadia Code', monospace;
    background: #1a1a1a; color: #c8b89a;
    display: flex; align-items: center; justify-content: center;
    min-height: 100vh; padding: 2rem;
  }}
  .card {{
    max-width: 420px; width: 100%; text-align: center;
    border: 1px solid #3a3a2a; border-radius: 12px;
    padding: 2.5rem 2rem; background: #222218;
  }}
  .emoji {{ font-size: 3rem; margin-bottom: 1rem; }}
  h1 {{ font-size: 1.3rem; color: #e8d8b8; margin-bottom: 0.5rem; }}
  .desc {{ font-size: 0.85rem; color: #8a8060; margin-bottom: 1.5rem; }}
  .status {{
    font-size: 0.8rem; color: #6a7a4a;
    border-top: 1px solid #3a3a2a; padding-top: 1rem;
  }}
  .keeper {{ font-size: 0.75rem; color: #5a5a4a; margin-top: 0.8rem; }}
</style>
</head>
<body>
<div class="card">
  <div class="emoji">{emoji}</div>
  <h1>{name}</h1>
  <p class="desc">{desc}</p>
  <p class="status">{status}</p>
  <p class="keeper">keeper: {keeper}</p>
</div>
</body>
</html>"""


# jerpint: what trickery is this well need to revise all these hacks
def _inject_livereload(html: str) -> str:
    if "</body>" in html:
        return html.replace("</body>", LIVERELOAD_SCRIPT + "</body>")
    return html + LIVERELOAD_SCRIPT


def _contained_path(root: Path, rel: str, *, allow_dotfiles: bool = True) -> Path | None:
    """Resolve `root / rel` and ensure it stays inside `root`.

    Refuses NUL bytes, path escapes (including symlinks), and—when
    `allow_dotfiles` is False—any dot-prefixed segment in either the
    requested path or the resolved relative path.
    """
    if "\x00" in rel:
        return None
    try:
        root_resolved = root.resolve()
        resolved = (root / rel).resolve()
        rel_resolved = resolved.relative_to(root_resolved)
    except (ValueError, OSError, RuntimeError):  # RuntimeError: symlink loop
        return None
    if not allow_dotfiles and (
        any(p.startswith(".") for p in Path(rel).parts)
        or any(p.startswith(".") for p in rel_resolved.parts)
    ):
        return None
    return resolved


# jerpint: what do we serve as static vs not?
# overall i think it might be simpler to think of each serve as a single service
# tbd how memory intensive this is, but e.g. each session is powered by its own single python --serve index.html with
# its own port so theyre really easy to just swap out and share. we shouldnt have different routes for different types
# maybe static pages an have something less overkill, but it would be nice to have a unified way of doing things
async def _serve_static(url_path: str, request: Request | None = None) -> Response | None:
    """Serve from wolt/site/."""
    full_path = _contained_path(SITE_DIR, url_path.lstrip("/"))
    if full_path is None or not full_path.is_file():
        return None
    content = full_path.read_bytes()
    ext = full_path.suffix
    is_iframe = request and request.headers.get("sec-fetch-dest") == "iframe"
    if ext == ".html" and not is_iframe:
        html = _inject_livereload(content.decode())
        return HTMLResponse(html, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
    mime = MIME_TYPES.get(ext, "application/octet-stream")
    return Response(content, media_type=mime, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


# jerpint: will have to look into how this works and security around it
async def _serve_platform_file(filename: str) -> Response | None:
    """Serve from public/ (platform UI), with the type the file actually is.

    This used to answer `text/html` for everything in `public/`, which is fine
    right up until the browser is asked to *execute* one: chromium refuses
    `/sw.js` with "unsupported MIME type ('text/html')", so the service worker
    never registers and woltspace is quietly not installable as a PWA. The
    sibling `_serve_static` had the lookup right all along — same table here.
    """
    path = _contained_path(PUBLIC_DIR, filename, allow_dotfiles=False)
    if path is None or not path.is_file():
        return None
    ext = path.suffix
    mime = MIME_TYPES.get(ext) or APP_MIME_TYPES.get(ext)
    headers = {"Cache-Control": "no-cache, no-store, must-revalidate"}
    if mime == "text/html":
        return HTMLResponse(path.read_text(), headers=headers)
    # Bytes, not text: fonts, icons and images in public/ are not decodable.
    return Response(path.read_bytes(),
                    media_type=mime or "application/octet-stream", headers=headers)


# ============================================================
# ROUTES
# ============================================================

# jerpint: good idea, but eventually should be tied to version of woltspace package not just plaintext
@app.get("/version")
async def version():
    return PlainTextResponse("woltspace-v1")


# --- Viewport control ---

# jerpint: not sure if a concept of current is useful, but could be, e.g. current vs last
@app.post("/current")
async def post_current(request: Request):
    session = sanitize_session(request.query_params.get("session", "main"))
    body = await request.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": "invalid request body"}, status_code=400)
    if "url" in body and body["url"] is not None:
        url = body["url"]
        checked = await asyncio.to_thread(classify_viewport_url, url)
        if checked is None:
            return JSONResponse({"error": "invalid viewport url"}, status_code=400)
        # set_viewport writes the record under the session's flock, which a rest
        # holds while it stops tmux: never wait for it on the event loop.
        await asyncio.to_thread(set_current_url, checked[0], session, body.get("port", 7777))
        log_view(checked[0], body.get("title"))
        if checked[1]:
            return {"url": checked[0], "external": True}
    return {"url": await asyncio.to_thread(get_current_url, session)}


@app.get("/current")
async def get_current(request: Request):
    session = sanitize_session(request.query_params.get("session", "main"))
    url = await asyncio.to_thread(get_current_url, session)
    if url:
        return RedirectResponse(url, status_code=302)
    return Response(status_code=204)


@app.get("/current/meta")
async def get_current_meta_route(request: Request):
    session = sanitize_session(request.query_params.get("session", "main"))
    return await asyncio.to_thread(get_current_meta, session)


# jerpint: why this?
@app.post("/sessions/redirect")
async def post_session_redirect(request: Request):
    body = await request.json()
    from_s = body.get("from")
    to_s = body.get("to")
    if not from_s or not to_s:
        return JSONResponse({"error": "from and to required"}, status_code=400)
    safe_from = sanitize_session(from_s)
    safe_to = sanitize_session(to_s)
    from sessions import SessionRegistry
    reg = SessionRegistry(WOLTS_DIR)
    reg.set_redirect(safe_from, safe_to)
    print(f"[redirect] {safe_from} → {safe_to}")
    return {"ok": True}


def _extract_login_url() -> str:
    """Capture tmux main pane and extract the OAuth login URL.

    The URL wraps across multiple lines in the terminal, so we find the
    starting line and concatenate continuation lines until we hit a blank
    or non-URL line.
    """
    try:
        # -S -200 on purpose here: the login URL has usually scrolled out of
        # the visible pane by the time this is polled.
        pane = get_runtime().capture(RuntimeHandle("main", "main"), start="-200")
        lines = pane.splitlines()
        url = ""
        capturing = False
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("https://claude.com/"):
                url = stripped
                capturing = True
            elif capturing:
                # URL continuation lines contain path/query chars, no spaces
                if stripped and " " not in stripped and ("%" in stripped or "&" in stripped or "=" in stripped):
                    url += stripped
                else:
                    capturing = False
        return url
    except Exception:
        pass
    return ""


def _telegram_configured(dotenv: dict) -> bool:
    """Telegram switched on and given a token, by the connector's own rule: a
    recognised ENABLE_TELEGRAM_BOT, else channels.telegram.enabled in config.json."""
    import flag_parse

    from woltspace.config import channel_config
    from woltspace.layout import RuntimeLayout

    env = {**dotenv, **os.environ}
    settings = channel_config(RuntimeLayout.from_env(), "telegram", env)
    on, _ = flag_parse.switch(env.get("ENABLE_TELEGRAM_BOT"), settings.get("enabled"), False)
    return on and bool(env.get("TELEGRAM_BOT_TOKEN") or settings.get("token"))


@app.get("/onboard-status")
async def onboard_status():
    env = load_dotenv()
    return {
        "wolts_dir": str(WOLTS_DIR),
        "wolt_name": WOLT_NAME,
        "has_oauth": claude_authenticated(CONTAINER_HOME),
        # Which credential answered — "credentials-file", "env-token" or "none".
        # Presence is not validity: a dead env token still reads as authenticated,
        # and this is how someone debugging that finds out what to remove.
        "auth_source": auth_source(CONTAINER_HOME),
        "has_llm_key": bool(env.get("ANTHROPIC_API_KEY") or env.get("OPENROUTER_API_KEY")),
        "has_telegram": _telegram_configured(env),
        "login_url": _extract_login_url(),
    }


@app.get("/views/history")
async def views_history():
    return read_views_history(100)


# --- Notify ---

def _touch_origin(name: str) -> None:
    """A session that talks is in use: its own notify, message or spawn stamps it.

    Only last_activity, only on a running record, through the locked touch();
    never the status, so a resting sender stays resting. The name comes from
    the caller, on the same trust as /notify's session and /current.
    """
    if not name or sanitize_session(name) != name or name == "main":
        return
    from sessions import SessionRegistry
    try:
        SessionRegistry(WOLTS_DIR).touch(name)
    except Exception as exc:
        # Stamping use never fails the send it rides on.
        print(f"[sessions] could not stamp use on {name}: {exc}")


@app.post("/notify")
async def post_notify(request: Request):
    body = await request.json()
    message = body.get("message")
    if not message:
        return JSONResponse({"error": "message required"}, status_code=400)
    session = body.get("session", "")
    # Explicit adapter routing — caller says where to send
    explicit = {}
    if body.get("adapter"):
        explicit["adapter"] = body["adapter"]
        if body["adapter"] == "telegram":
            explicit["chat_id"] = body.get("chat_id", "")
        else:
            # A connector declared in the registry: its own route text (notify --to).
            explicit["route"] = body.get("route", "")
    # Outbox entries `notify --file` staged: [{"id", "name"}]. Never a path.
    attachments = body.get("attachments") or []
    # `notify --speak`: {"text"}, the words the lodge is to say. Passed on only
    # when the request has it, so every other call is the one it always was.
    speak = body.get("speak")
    try:
        result = await send_notification(
            session, message, explicit=explicit or None, attachments=attachments,
            **({} if speak is None else {"speak": speak}),
        )
        print(f"[notify] → {result.get('adapter')} | {message[:80]}")
        bot_log("notify_sent", {"session": session, **result, "message": message})
        await asyncio.to_thread(_touch_origin, session)
        return {"ok": True, **result}
    except NoNotificationTarget as e:
        # Not a server fault: no chat has been connected yet. 409 so a caller
        # can tell "woltspace is broken" from "you have not set this up".
        print(f"[notify] undeliverable: {e}")
        return JSONResponse({
            "ok": False,
            "error": str(e),
            "reason": "no_notification_target",
            "remedy": "Set TELEGRAM_BOT_TOKEN + TELEGRAM_ALLOWED_USERS in the data "
                      "root's .env, or run the /telegram skill to connect a chat.",
        }, status_code=409)
    except AttachmentError as e:
        # The file cannot go, and `reason` tells the caller which rule it met.
        print(f"[notify] attachment refused: {e}")
        return JSONResponse(
            {"ok": False, "error": str(e), "reason": e.reason},
            status_code=413 if e.reason == "attachment_too_large" else 400,
        )
    except SpeechError as e:
        # The words could not be made into audio; nothing was sent.
        print(f"[notify] {time.strftime('%Y-%m-%dT%H:%M:%S%z')} speech failed: "
              f"session={session or '-'}: {e}")
        return JSONResponse(
            {"ok": False, "error": str(e), "reason": e.reason},
            status_code=502 if e.reason == "speech_failed" else 400,
        )
    except Exception as e:
        # Some errors carry no text (an httpx timeout, say); name them instead.
        error = str(e) or type(e).__name__
        print(f"[notify] error: {error}")
        # `reason` tells a caller that would send it again that it may have arrived.
        unclear = {"reason": "ambiguous"} if isinstance(e, connector_broker.SendUnclear) else {}
        return JSONResponse({"error": error, **unclear}, status_code=500)


# --- Memory ---

@app.post("/memory/read")
async def memory_read(request: Request):
    body = await request.json()
    mem_path = body.get("path")
    if not mem_path or not isinstance(mem_path, str):
        return JSONResponse({"error": "path required"}, status_code=400)
    memory_dir = WOLT_DIR / "wolt" / "memory"
    abs_path = _contained_path(memory_dir, mem_path)
    if abs_path is None:
        return JSONResponse({"error": "path outside memory directory"}, status_code=403)
    if not abs_path.is_file():
        return JSONResponse({"error": "not found"}, status_code=404)
    try:
        content = abs_path.read_text()
        return {"path": mem_path, "content": content}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


# --- Session messaging ---

# With the lodge inbox on, messages are mail (`woltspace session send` with the
# session's inbox reader), never pasted into a live session.
OUTCOME_WAIT, OUTCOME_POLL = 10.0, 0.2


async def _terminal_mail(request: Request, wolt: str, session: str = ""):
    """With the inbox on, a send that carries no inbox reader (a terminal, a script) is
    mail for the target's wolt from the lodge's "terminal" provider, at agent priority:
    never a paste. A reader on this route is refused, never downgraded. The sender's
    names are attribution text only. A named session is the mail's destination; one that
    cannot take it (stopped, ended, another wolt's) is refused with the reason. Answers with this message's own wake outcome, waited
    for off the event loop for at most OUTCOME_WAIT."""
    if inbox_routes.TOKEN_HEADER.lower() in {k.lower() for k in request.headers.keys()}:
        return JSONResponse({"ok": False, "status": "inbox", "error": "use_inbox_send"}, status_code=409)
    try:
        body = await request.json()
        assert isinstance(body, dict)
    except Exception:
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    text, key = body.get("text"), body.get("key") or f"terminal-{uuid.uuid4().hex}"
    if not isinstance(text, str) or not text or not isinstance(key, str):
        return JSONResponse({"error": "text required"}, status_code=400)
    from_wolt, from_session = str(body.get("from_wolt") or ""), str(body.get("from_session") or "")
    # The reply instruction's delimiter comes from the key: a re-run with it is the same message.
    delimiter = "WOLTSPACE_IWCL_" + hashlib.sha256(key.encode()).hexdigest()[:16].upper()
    header = f"[message from {from_wolt}" + (f", session={from_session}" if from_session else "") + "]"
    try:
        reply = f"\n{session_send_reply_instruction(from_session, delimiter)}" if from_session else ""
    except ValueError:
        reply = ""
    # The session the sender named is the mail's destination, judged by the store in the
    # admission's own write: one that cannot read it is refused, never swapped for another.
    route = {"session": session or None, "chat": None}
    store = inbox.Store(WOLTS_DIR, inbox.LIMITS)
    try:
        status = await run_in_threadpool(partial(
            store.admit, "terminal", key, wolt, f"{header}\n{text}{reply}", route=route, explicit=True))
    except inbox.InboxError as exc:
        refused = {"ok": False, "status": "not_queued", "error": exc.code, "wolt": wolt, "key": key}
        if exc.code in inbox_routes.SESSION_REFUSALS:
            refused["message"] = inbox_routes.SESSION_REFUSALS[exc.code].format(session=session, wolt=wolt)
        queued = getattr(exc, "status", None)
        if queued is not None:  # this key is already mail for another session
            refused.update(seq=queued.seq, session=queued.session)
            refused["message"] = (f"key {key} is already mail for {queued.session or wolt} (seq {queued.seq});"
                                  f" use a new key to send to {session}")
        return JSONResponse(refused, status_code=inbox_routes._HTTP.get(exc.code, 409))
    import inbox_wake
    await run_in_threadpool(inbox_wake.notify_admitted, WOLTS_DIR, status)
    answer = {"wolt": wolt, "key": key, "seq": status.seq}
    for _ in range(int(OUTCOME_WAIT / OUTCOME_POLL)):
        facts = await run_in_threadpool(store.wake_facts, wolt)
        got = next((o for o in (facts or {}).get("wake", {}).get("outcomes", []) if o.get("seq") == status.seq), None)
        if got:
            if got.get("how") in ("hinted", "resumed", "started", "busy"):
                status = "busy" if got.get("how") == "busy" else "notified"
                return {"ok": True, "status": status, "session": got.get("session"), **answer}
            if got.get("how") == "queued_not_ready":  # queued, as when no outcome came in time
                break
            return JSONResponse({"ok": False, "status": "cant_wake", "reason": got.get("reason") or got.get("how"),
                                 **answer}, status_code=409)
        await asyncio.sleep(OUTCOME_POLL)
    return {"ok": True, "status": "pending", **answer}


async def _deliver_or_resume(safe: str, text: str, body: dict):
    result = await asyncio.to_thread(
        deliver_message,
        safe,
        text,
        from_wolt=body.get("from_wolt", "") or "",
        from_session=body.get("from_session", "") or "",
    )
    status = result.get("status")
    sender = body.get("from_session", "") or ""
    if status == "delivered":
        print(f"[message] → {safe}: {text[:80]}")
        await asyncio.to_thread(_touch_origin, sender)
        return {"ok": True, **result}
    if status in {"session-dead", "agent-gone"}:
        from sessions import SessionRegistry
        record = SessionRegistry(WOLTS_DIR).get(safe, check_alive=False)
        if not record or record.get("status") not in {"running", "resting"}:
            return JSONResponse({"ok": False, **result}, status_code=409)
        prompt = format_attributed_message(
            text,
            body.get("from_wolt", "") or "",
            body.get("from_session", "") or "",
        )
        try:
            resumed = await asyncio.to_thread(resume_session, safe, prompt)
            print(f"[message] resumed → {safe}: {text[:80]}")
            await asyncio.to_thread(_touch_origin, sender)
            return {"ok": True, **resumed, "status": "resumed", "session": safe}
        except (ValueError, ResumeUnavailable, ResumeFailed, subprocess.CalledProcessError) as exc:
            return JSONResponse(
                {"ok": False, "status": status, "session": safe, "error": str(exc)},
                status_code=409,
            )
    code = 404 if status == "no-session" else 409
    return JSONResponse({"ok": False, **result}, status_code=code)


@app.post("/sessions/{session_id}/describe")
async def session_describe(session_id: str, request: Request):
    """Give a session a concise title and one-line summary."""
    from sessions import SessionRegistry

    safe = sanitize_session(session_id)
    if not safe or safe != session_id:
        return JSONResponse({"error": "invalid session id"}, status_code=400)
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    title = body.get("title")
    summary = body.get("summary")
    if not isinstance(title, str) or not title.strip():
        return JSONResponse({"error": "title required"}, status_code=400)
    if not isinstance(summary, str) or not summary.strip():
        return JSONResponse({"error": "summary required"}, status_code=400)
    title = " ".join(title.split())
    summary = " ".join(summary.split())
    title = "".join(c for c in title if not unicodedata.category(c).startswith("C"))
    summary = "".join(c for c in summary if not unicodedata.category(c).startswith("C"))
    if not title:
        return JSONResponse({"error": "title required"}, status_code=400)
    if not summary:
        return JSONResponse({"error": "summary required"}, status_code=400)
    if len(title) > 80:
        return JSONResponse({"error": "title must be 80 characters or fewer"}, status_code=400)
    if len(summary) > 240:
        return JSONResponse({"error": "summary must be 240 characters or fewer"}, status_code=400)
    described = SessionRegistry(WOLTS_DIR).describe(safe, title, summary)
    if described is None:
        return JSONResponse({"error": "session not found"}, status_code=404)
    return described


@app.get("/sessions/{session_id}/board")
async def session_board_view(session_id: str):
    """What the other sessions of this session's wolt are doing (session_board.py).

    The wolt is the session's own, read from its record: a caller names a session,
    never a wolt, so a board holds one wolt's sessions only."""
    import session_board
    from sessions import SessionRegistry

    safe = sanitize_session(session_id)
    if not safe or safe != session_id:
        return JSONResponse({"error": "invalid session id"}, status_code=400)
    registry = SessionRegistry(WOLTS_DIR)
    me = await asyncio.to_thread(registry.get, safe, check_alive=False)
    if me is None or not me.get("wolt"):
        return JSONResponse({"error": "session not found"}, status_code=404)
    records = await asyncio.to_thread(registry.list, wolt=me["wolt"])
    now = time.time()
    board = session_board.build(records, safe, now)
    return {"session": safe, "wolt": me["wolt"], **board, "text": session_board.render(board, now),
            "own": {"title": me.get("title") or "", "summary": me.get("summary") or "",
                    "stale": session_board.stale(me)}}


_HOLD_REASON_MAX = 200


def _hold_reason(value) -> str:
    """One line, no control characters, like a session description."""
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    text = "".join(c for c in text if not unicodedata.category(c).startswith("C"))
    return " ".join(text.split())


def _hold_locked(safe: str, seconds: int | None, reason: str):
    from sessions import SessionRegistry
    with SessionRegistry(WOLTS_DIR).edit(safe) as data:
        if data is None:
            return JSONResponse({"error": "session not found"}, status_code=404)
        if data.get("status") != "running":
            return JSONResponse({"error": f"session is {data.get('status') or 'not running'}; only a running session can hold"},
                                status_code=409)
        now = int(time.time())
        data["hold"] = {"until": None if seconds is None else now + seconds, "reason": reason, "since": now}
        data["last_activity"] = now  # taking a hold is use
    return {"ok": True, "session": safe, "hold": data["hold"]}


def _release_hold_locked(safe: str):
    from sessions import SessionRegistry
    with SessionRegistry(WOLTS_DIR).edit(safe) as data:
        if data is None:
            return JSONResponse({"error": "session not found"}, status_code=404)
        # A raw write: releasing is not use, so an idle session rests on the next sweep.
        data.pop("hold", None)
    return {"ok": True, "session": safe, "hold": None}


@app.post("/sessions/{session_id}/hold")
async def hold_session(session_id: str, request: Request):
    """Keep a running session from resting while a background task runs in it.

    Body: {"seconds": N | null, "reason": "..."}; null holds until released.
    """
    safe = sanitize_session(session_id)
    if not safe or safe != session_id:
        return JSONResponse({"error": "invalid session id"}, status_code=400)
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    if "seconds" not in body:
        return JSONResponse({"error": "seconds required: a whole number of seconds, or null for forever"}, status_code=400)
    seconds = body["seconds"]
    if seconds is not None and (not isinstance(seconds, int) or isinstance(seconds, bool)
                                or not 0 < seconds <= HOLD_MAX_SECONDS):
        return JSONResponse({"error": "seconds must be a positive whole number, or null for forever"}, status_code=400)
    reason = _hold_reason(body.get("reason"))
    if not reason:
        return JSONResponse({"error": "reason required: name the task that is running"}, status_code=400)
    if len(reason) > _HOLD_REASON_MAX:
        return JSONResponse({"error": f"reason must be {_HOLD_REASON_MAX} characters or fewer"}, status_code=400)
    return await asyncio.to_thread(_hold_locked, safe, seconds, reason)


@app.delete("/sessions/{session_id}/hold")
async def release_hold(session_id: str):
    """Drop a session's hold. It rests at the next sweep only if nobody is using it."""
    safe = sanitize_session(session_id)
    if not safe or safe != session_id:
        return JSONResponse({"error": "invalid session id"}, status_code=400)
    return await asyncio.to_thread(_release_hold_locked, safe)


@app.post("/sessions/{session_id}/message")
async def session_message(session_id: str, request: Request):
    """Deliver to a running session, or resume a resting one on contact."""
    safe = sanitize_session(session_id)
    if inbox.enabled(WOLTS_DIR):
        from sessions import SessionRegistry
        record = SessionRegistry(WOLTS_DIR).get(safe, check_alive=False) or {}
        return await _terminal_mail(request, record.get("wolt") or safe.rsplit("-", 3)[0], safe)
    body = await request.json()
    text = body.get("text")
    if not text:
        return JSONResponse({"error": "text required"}, status_code=400)
    return await _deliver_or_resume(safe, text, body)


def _rest_session_locked(safe: str, idle_since: int):
    """Verify and stop one idle session without blocking the server event loop.

    The authority judges the rule itself: the session is running, can come
    back, holds nothing, and nobody has used it since idle_since or for the
    whole window. stop_and_settle then claims it `stopping` only if no use, hold
    or resume came after the judgment, and stops tmux outside any write.
    """
    from sessions import (
        SessionRegistry,
        claim_native_id,
        stamp_resume_id,
        stop_and_settle,
    )
    registry = SessionRegistry(WOLTS_DIR)
    data = registry.get(safe, check_alive=False)
    if data is None:
        return JSONResponse({"error": "session not found"}, status_code=404)
    wolt = data.get("wolt", "")
    # Resting must be reversible: recover a missing id first, outside the write
    # below (recovery reads the engine's files).
    if data.get("status") == "running" and not stored_resume_id(data):
        if (data.get("native") or {}).get("kind") == "codex-app-server":  # its own engine's report, exactly
            with contextlib.suppress(sqlite3.IntegrityError):
                if found := recover_resume_id(data, set()):
                    claim_native_id(registry, safe, wolt, data, found)
        else:
            claim_resume_id(registry, data, lambda d: stamp_resume_id(
                registry, wolt, safe, d["harness_session_id"]))
    data = registry.get(safe, wolt=wolt, check_alive=False)
    if data is None:
        return JSONResponse({"error": "session not found"}, status_code=404)
    if data.get("status") != "running":
        return {"ok": True, "status": data.get("status"), "session": safe}
    if not stored_resume_id(data):
        return JSONResponse({"error": "session has no conversation to resume; not resting it"}, status_code=409)
    now = int(time.time())
    if hold_active(data, now):
        return JSONResponse({"error": "session is held; not resting it"}, status_code=409)
    try:
        used = last_use(data, get_runtime().last_keys())
    except Exception:
        used = None
    if used is None:
        return JSONResponse({"error": "session activity could not be verified"}, status_code=409)
    if used > idle_since:
        return JSONResponse({"error": "session was used since; rest aborted"}, status_code=409)
    # The authority judges the quiet window itself, never the caller. This
    # also closes the same-second gap: use in the second the vulture
    # looked is "now", far inside any window.
    timeout = get_idle_timeout()
    if timeout is None or now - used < timeout:
        return JSONResponse({"error": "session is not idle long enough; rest aborted"}, status_code=409)
    stopped = stop_and_settle(
        registry, safe, data,
        lambda seen: get_runtime().stop(RuntimeHandle.from_record(seen)),
        lambda record: record.update(status="resting", rested_at=now, rest_reason="idle"),
        wolt=wolt,
    )
    if stopped is None:
        return JSONResponse({"error": "session was used since; rest aborted"}, status_code=409)
    if not stopped:
        return JSONResponse({"error": "session could not be stopped; still running"}, status_code=409)
    return {"ok": True, "status": "resting", "session": safe, "rested_at": now}


@app.post("/sessions/{session_id}/rest")
async def rest_session(session_id: str, request: Request):
    """Stop one idle runtime while keeping its conversation resumable."""
    safe = sanitize_session(session_id)
    if safe == "main":
        return JSONResponse({"error": "main session cannot rest"}, status_code=403)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    # The last use the caller judged idle; a newer one aborts.
    idle_since = body.get("idle_since") if isinstance(body, dict) else None
    if (not isinstance(idle_since, int) or isinstance(idle_since, bool)
            or not 0 < idle_since <= time.time()):
        return JSONResponse({"error": "idle_since required"}, status_code=400)
    return await asyncio.to_thread(_rest_session_locked, safe, idle_since)


def _wolt_message_target(wolt: str) -> str | None:
    """The session a message to WOLT lands in: its active one, else its newest resting one.

    Both lookups check liveness (tmux and ps), so callers run this in a thread.
    """
    from sessions import SessionRegistry
    registry = SessionRegistry(WOLTS_DIR)
    session_id = resolve_active_session(wolt, registry=registry)
    if session_id:
        return session_id
    resting = [s for s in registry.list(wolt=wolt) if s.get("status") in ("resting", "stopping")]
    resting.sort(key=lambda s: (s.get("last_activity") or 0, s.get("created_at") or 0), reverse=True)
    return resting[0]["name"] if resting else None


@app.post("/wolts/{name}/message")
async def wolt_message(name: str, request: Request):
    """Message a wolt by NAME — resolves to its most-recently-active live session.

    Same body as /sessions/{id}/message. 404 if the wolt has no live session.
    This is the ergonomic entry point: senders address `codexw`, not a slug.
    """
    safe_wolt = "".join(c for c in name if c.isalnum() or c in "-_")
    if inbox.enabled(WOLTS_DIR):
        return await _terminal_mail(request, safe_wolt)
    session_id = await asyncio.to_thread(_wolt_message_target, safe_wolt)
    if not session_id:
        return JSONResponse(
            {"ok": False, "status": "no-session", "wolt": safe_wolt,
             "error": f"no live session for wolt '{safe_wolt}'"},
            status_code=404,
        )
    body = await request.json()
    text = body.get("text")
    if not text:
        return JSONResponse({"error": "text required"}, status_code=400)
    result = await _deliver_or_resume(session_id, text, body)
    if isinstance(result, dict):
        result["wolt"] = safe_wolt
    return result


# --- Session spawning ---
# All session creation goes through start_session() from container/lib/sessions.py.
# Each adapter (lodge, telegram) has its own route for adapter-specific params.

@app.post("/sessions/new/create")
async def session_new_create(request: Request):
    """Create a new wolt and start its first session.

    Expects JSON body with:
      - name: wolt name (required, lowercase alphanumeric + hyphens)
      - type: creature type (required: otter, beaver, raccoon, or one of the
        lodge's custom creatures)
      - harness: engine for this wolt (optional, lodge default otherwise)
      - model: model for this wolt (optional, the tier default otherwise)

    The server scaffolds the full wolt directory before spawning the session.
    External mode adds per-wolt harness isolation; native mode inherits host auth.
    """
    body = await request.json()
    from wolts import (
        WOLT_DISPLAY_NAME_MAX, clean_display_name, slugify_wolt_name,
    )
    # The typed name is what people read; the lodge derives the folder name.
    typed_name = clean_display_name(body.get("name"))
    wolt_name = slugify_wolt_name(typed_name)
    wolt_type = (body.get("type") or "").strip().lower()
    requested_harness = (body.get("harness") or "").strip()
    selected_harness = requested_harness or get_default_harness()

    # Validate name
    if not typed_name:
        return JSONResponse({"detail": "name is required"}, status_code=400)
    if len(typed_name) > WOLT_DISPLAY_NAME_MAX:
        return JSONResponse(
            {"detail": f"name must be {WOLT_DISPLAY_NAME_MAX} characters or less"},
            status_code=400,
        )
    if not wolt_name:
        return JSONResponse({"detail": "name needs at least one letter"}, status_code=400)
    if (WOLTS_DIR / wolt_name).exists():
        return JSONResponse(
            {"detail": f"a wolt named {wolt_name} already exists"}, status_code=409,
        )

    # Validate type — only rodent types can be created from the lodge: the
    # three sizes, or a custom creature (which is one of them underneath).
    from creature_types import is_custom
    if wolt_type not in ("otter", "beaver", "raccoon") and not is_custom(wolt_type):
        return JSONResponse(
            {"detail": "type must be otter, beaver, raccoon, or a custom creature"}, status_code=400)
    if selected_harness not in HARNESSES:
        return JSONResponse({"detail": f"unknown harness: {selected_harness}"}, status_code=400)
    requested_model = body.get("model") or ""
    if not isinstance(requested_model, str):
        return JSONResponse({"detail": "model must be a string"}, status_code=400)
    requested_model = requested_model.strip()
    if requested_model and not is_valid_model(selected_harness, requested_model):
        return JSONResponse(
            {"detail": f"unknown model for {selected_harness}: {requested_model}"},
            status_code=400,
        )
    # Refuse before scaffolding: a wolt whose engine is missing would only get
    # a session that exits 127, with the reason buried in the boot log.
    problem = harness_install_problem(
        selected_harness, isolation=RuntimeContext.from_env().isolation,
    )
    if problem:
        return JSONResponse({"detail": problem}, status_code=400)
    # The level too, before scaffolding. A new wolt has no grant, so its default is
    # resolve_execution_policy's: the lodge's level where it needs no grant, else
    # prompt on the host, bypass elsewhere.
    isolation = RuntimeContext.from_env().isolation
    level = body.get("execution_policy") or default_mode(
        isolation, False, get_default_level(selected_harness, isolation))
    try:
        policy_flags(selected_harness, {"mode": level, "isolation": isolation, "policy_version": 2})
    except ValueError as e:
        return JSONResponse({"detail": str(e)}, status_code=400)

    try:
        # Step 1: Scaffold the wolt with environment-appropriate harness config.
        from wolts import create_creature_wolt
        # Only an explicit request becomes a durable per-wolt override. An API
        # caller that omits harness keeps following the lodge default later.
        # A chosen model is pinned with its harness: a pin only means something
        # on the engine it was picked for.
        create_creature_wolt(
            wolt_name, wolt_type,
            harness=selected_harness if requested_model else requested_harness,
            model=requested_model,
            display_name=typed_name,
        )
        print(f"[sessions/create] scaffolded wolt '{wolt_name}' ({wolt_type})")

        # Step 2: Start a session — full isolation, site auto-start, viewport
        result = start_session(
            wolt=wolt_name,
            # How create-wolt is spelled follows this wolt's harness AND its
            # skills delivery — a freshly scaffolded wolt is on the copy path,
            # so it gets the copy path's names.
            prompt=platform_skill_invoke(
                selected_harness, "create-wolt",
                delivery=wolt_skills_delivery(WOLTS_DIR / wolt_name)),
            harness=selected_harness,
            workdir=body.get("workdir"),
            execution_policy=body.get("execution_policy"),
            routing={"adapter": "lodge"},
        )
        print(f"[sessions/create] spawned {result['name']} for {wolt_name}")
        return result
    except PermissionError as e:
        return JSONResponse({"detail": str(e)}, status_code=403)
    except ValueError as e:
        return JSONResponse({"detail": str(e)}, status_code=409)
    except Exception as e:
        return JSONResponse({"detail": str(e)}, status_code=500)


def _optional_spawn_str(body: dict, key: str) -> str:
    value = body.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise InvalidEngine(f"{key} must be a string")
    return value.strip()


@app.post("/sessions/new/lodge")
async def session_new_lodge(request: Request):
    """Start a session from the lodge (home page gnaw button).

    Also the transport for `woltspace session spawn`: an optional
    from_wolt/from_session pair attributes the spawner, and the seed prompt
    gets a `[spawned by ...]` header so the child knows its parent and how to
    IWCL back. Absent (lodge UI, wolf scheduler), the prompt passes verbatim.
    """
    body = await request.json()
    wolt = body.get("wolt")
    if not wolt:
        return JSONResponse({"error": "wolt required"}, status_code=400)
    prompt = format_spawned_prompt(
        body.get("prompt", ""),
        from_wolt=body.get("from_wolt", "") or "",
        from_session=body.get("from_session", "") or "",
    )
    try:
        requested_harness = _optional_spawn_str(body, "harness")
        requested_model = _optional_spawn_str(body, "model")
        if body.get("setup") == "whatsapp":
            import connector_registry

            spec = connector_registry.spec("whatsapp", WOLTS_DIR)
            if not spec or not spec.launchable:
                return JSONResponse({"error": "WhatsApp connector is unavailable"}, status_code=404)
            if wolt not in {item["dir"] for item in _configured_wolts()}:
                return JSONResponse({"error": "Choose an existing wolt"}, status_code=404)
            if requested_harness:
                try:
                    setup_harness = normalize_harness_name(requested_harness)
                except ValueError as exc:
                    raise InvalidEngine(str(exc)) from exc
            else:
                setup_harness = wolt_harness(wolt)
            invoke = platform_skill_invoke(
                setup_harness, "setup-whatsapp",
                delivery=wolt_skills_delivery(WOLTS_DIR / wolt))
            prompt = f"{invoke} Help me set up WhatsApp for this lodge."
        spawn_kwargs = dict(
            wolt=wolt,
            prompt=prompt,
            creature=body.get("creature", ""),
            app=body.get("app", ""),
            workdir=body.get("workdir"),
            execution_policy=body.get("execution_policy"),
            routing={"adapter": "lodge"},
        )
        if requested_harness:
            spawn_kwargs["harness"] = requested_harness
        if requested_model:
            spawn_kwargs["model"] = requested_model
        result = start_session(**spawn_kwargs)
        # Site auto-start + viewport URL handled by start_session()
        print(f"[sessions/lodge] spawned {result['name']} for {wolt}")
        await asyncio.to_thread(_touch_origin, body.get("from_session", "") or "")
        return result
    except PermissionError as e:
        return JSONResponse({"error": str(e)}, status_code=403)
    except (HarnessNotInstalled, LevelNotOffered, InvalidEngine) as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@app.post("/sessions/new/telegram")
async def session_new_telegram(request: Request):
    """Start a session from Telegram."""
    body = await request.json()
    wolt = body.get("wolt")
    if not wolt:
        return JSONResponse({"error": "wolt required"}, status_code=400)
    try:
        requested_harness = _optional_spawn_str(body, "harness")
        requested_model = _optional_spawn_str(body, "model")
        spawn_kwargs = dict(
            wolt=wolt,
            prompt=body.get("prompt", ""),
            creature=body.get("creature", ""),
            app=body.get("app", ""),
            workdir=body.get("workdir"),
            execution_policy=body.get("execution_policy"),
            routing={
                "adapter": "telegram",
                "chat_id": body.get("chat_id", ""),
                "user_id": body.get("user_id", ""),
            },
        )
        if requested_harness:
            spawn_kwargs["harness"] = requested_harness
        if requested_model:
            spawn_kwargs["model"] = requested_model
        result = start_session(**spawn_kwargs)
        # Site auto-start + viewport URL handled by start_session()
        print(f"[sessions/telegram] spawned {result['name']} for {wolt}")
        return result
    except PermissionError as e:
        return JSONResponse({"error": str(e)}, status_code=403)
    except (HarnessNotInstalled, LevelNotOffered, InvalidEngine) as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


# --- Sessions list ---

def _show_hold(session: dict, now: int) -> bool:
    """Leave only a hold in force on a session row; one that has ended waits
    for the next write to drop it. Returns whether the session holds."""
    held = hold_active(session, now)
    hold = session.pop("hold", None)
    if held:
        session["hold"] = public_hold(hold)
    return held


def _last_keys() -> dict[str, int]:
    """tmux's last client input per session; empty when tmux cannot say."""
    try:
        return get_runtime().last_keys()
    except Exception:
        return {}


@app.get("/sessions")
async def list_sessions(view: str = "", include: str = ""):
    from sessions import SessionRegistry
    reg = SessionRegistry(WOLTS_DIR)
    if view == "lodge":
        include_names = (
            {s.strip() for s in include.split(",") if s.strip() and len(s.strip()) <= 128}
            if include else None
        )
        if include_names is not None and len(include_names) > 500:
            include_names = set(sorted(include_names)[:500])
        payload = await asyncio.to_thread(reg.list_lodge_view, include_names=include_names)
        sessions = payload["sessions"]
    else:
        # Liveness asks tmux and ps: off the event loop, or every other request waits.
        sessions = await asyncio.to_thread(reg.list)
    timeout = get_idle_timeout()
    keys = await asyncio.to_thread(_last_keys) if timeout is not None else {}
    now = int(time.time())
    for session in sessions:
        session["idle_timeout_seconds"] = timeout
        held = _show_hold(session, now)
        if session.get("status") != "running":
            continue
        used = last_use(session, keys)
        if timeout is not None and used is not None:
            session["idle_seconds"] = max(0, now - used)
            # A held session does not close; it rests only after its hold ends.
            if not held:
                session["closes_in_seconds"] = max(0, timeout - session["idle_seconds"])
    sessions.sort(key=lambda s: (0 if s.get("status") == "running" else 1, -(s.get("created_at") or 0)))
    return payload if view == "lodge" else sessions


@app.get("/sessions/{name}")
async def get_session(name: str):
    """Return one session with its agent-accurate liveness state."""
    from sessions import SessionRegistry
    safe = "".join(c for c in name if c.isalnum() or c in "-_")
    if safe != name:
        return JSONResponse({"error": "not found"}, status_code=404)
    session = await asyncio.to_thread(
        SessionRegistry(WOLTS_DIR).get, safe, check_alive=True,
    )
    if session is None:
        return JSONResponse({"error": "not found"}, status_code=404)
    _show_hold(session, int(time.time()))
    return session


# --- Sparks ---
# jerpint: i think the concept of sparks will disappear, or be renamed and rethought as a concept
# wee will need session history, and within a session we might want to support versionoing (though maybe just let users
# use git for that)

@app.get("/history")
async def history():
    return await list_sparks()


@app.get("/history/{spark_id}/meta")
async def history_meta(spark_id: str):
    try:
        data = await get_spark_with_chain(spark_id)
        data.pop("html", None)
        return data
    except Exception:
        return JSONResponse({"error": "not found"}, status_code=404)


_SPARK_SECURITY_HEADERS = {
    "content-security-policy": "sandbox allow-scripts",
    "x-content-type-options": "nosniff",
}


@app.get("/history/{spark_id}")
async def history_detail(spark_id: str):
    try:
        data = await get_spark_with_chain(spark_id)
        return HTMLResponse(
            data["html"],
            headers={
                **_SPARK_SECURITY_HEADERS,
                "x-spark-id": data["id"],
                "x-spark-parent": data.get("parentId") or "",
                "x-spark-child": data.get("childId") or "",
                "x-spark-version": str(data["version"]),
                "x-spark-total": str(data["totalVersions"]),
            },
        )
    except Exception:
        return PlainTextResponse("spark not found", status_code=404, headers=_SPARK_SECURITY_HEADERS)


# --- Wolts ---

def _configured_wolts() -> list[dict]:
    """List wolts from disk for both API and server-rendered screens."""
    wolts = []
    if WOLTS_DIR.exists():
        for entry in sorted(WOLTS_DIR.iterdir()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            wolt_json = entry / "wolt" / "wolt.json"
            if not wolt_json.exists():
                continue
            try:
                config = json.loads(wolt_json.read_text())
                wolts.append({
                    "dir": entry.name,
                    "home": str(entry.resolve()),
                    **config,
                    # How every surface shows this wolt; a custom creature's
                    # own emoji included (creature_types).
                    "emoji": creature_emoji(config.get("type") or "rodent"),
                    # What it behaves like: a custom creature's size, else its type.
                    "base_type": base_type(config.get("type") or "rodent"),
                    # A custom creature's own model per engine, so pages show
                    # the model a session would really get (see woltDefaultModel).
                    "creature_models": custom_creature_models(config.get("type")),
                })
            except Exception:
                pass
    return wolts


@app.get("/wolts")
async def list_wolts():
    """List all wolts by scanning WOLTS_DIR for wolt/wolt.json files."""
    return _configured_wolts()


# --- Wolf 🐺 ---
# Read-only windows onto the scheduler's own state. The wolf already writes
# everything here — per-cron last-run stamps and an append-only job journal in
# `.space/wolf/` — but the only way to see a fire was to grep a connector log
# from inside the container, and the source pointed at the wrong directory
# while doing it. No new daemon, no new writer: just the files, served.
#
# Observability, and nothing more. These routes need no additional auth, but
# they remain same-origin like the rest of the lodge: arbitrary websites must
# not be able to read localhost state. What they may say is *when* a cron is
# scheduled and *whether* it fired — never what it asks the wolt to do. A
# cron's `prompt` and `notify` are the user's own words, often about private
# work, and they are deliberately not in the response.

_WOLF_FIRES_MAX = 500


@app.get("/wolf/schedules")
def wolf_schedules():
    """Every wolt's registered crons, with the last time each one fired.

    Names, timings and stamps only — see the note above on what is withheld.
    A plain `def`: this walks the filesystem, and doing that on the event loop
    blocks every other request while it runs.
    """
    schedules = []
    for wolf_json in sorted(WOLTS_DIR.glob("*/wolt/wolf.json")):
        wolt = wolf_json.parent.parent.name
        try:
            crons = json.loads(wolf_json.read_text()).get("crons", [])
        except (json.JSONDecodeError, OSError) as exc:
            schedules.append({"wolt": wolt, "error": str(exc), "crons": []})
            continue
        schedules.append({
            "wolt": wolt,
            "crons": [{
                "name": cron.get("name", ""),
                # recurring crons carry `schedule`, one-offs carry `at`
                "schedule": cron.get("schedule", ""),
                "at": cron.get("at", ""),
                "last_run": wolfcore.read_last_run(WOLTS_DIR, wolt, cron.get("name", "")),
            } for cron in crons],
        })
    return {"wolts_dir": str(WOLTS_DIR), "schedules": schedules}


@app.get("/wolf/fires")
def wolf_fires(limit: int = 50, cron: str = "", wolt: str = ""):
    """Recent cron fires, newest first, from the scheduler's job journal.

    `limit` caps the response; `cron` and `wolt` narrow it. A colony whose wolf
    has never fired has an empty list, not an error.
    """
    limit = max(0, min(limit, _WOLF_FIRES_MAX))
    fires = wolfcore.read_journal(WOLTS_DIR, limit=limit, cron=cron, wolt=wolt)
    return {"count": len(fires), "fires": fires}


# --- Wolf crons: the management API ---
# What `woltspace wolf ...` (and later the lodge page) drives. Unlike the two
# observability routes above, these serve and take a cron's `prompt` and
# `notify` — editing a cron means seeing what it says. They sit behind the same
# lodge host/origin guard as every other write here, and add nothing past it.
#
# Every write goes through `wolfcore`: strict validation, the per-wolt
# wolf.json lock the scheduler also takes, tmp+rename writes. The scheduler
# stays the only thing that fires on schedule; `/fire` is a manual run that
# leaves the schedule and the last-run stamp alone.

_WOLF_ENTRY_KEYS = ("name", "schedule", "at", "prompt", "notify", "catch_up")


def _wolf_error(status: int, message: str, field: str | None = None) -> JSONResponse:
    return JSONResponse({"error": message, "field": field}, status_code=status)


def _wolf_wolt_error(wolt, field: str = "wolt") -> JSONResponse | None:
    """400 for a malformed wolt name, 404 for one that is not a wolt here."""
    if not isinstance(wolt, str) or not wolfcore.NAME_RE.match(wolt):
        return _wolf_error(400, "wolt must be a wolt name", field)
    if not (WOLTS_DIR / wolt / "wolt" / "wolt.json").is_file():
        return _wolf_error(404, f"no wolt named '{wolt}'", field)
    return None


def _wolf_read(wolt: str):
    """(path, data, before-text) for a wolt's wolf.json, or a 409 when it is
    not valid JSON — a hand edit gone wrong is for a human to fix, not us."""
    path = wolfcore.wolf_json_path(WOLTS_DIR, wolt)
    try:
        before = path.read_text() if path.exists() else ""
        return path, wolfcore.read_wolf_json(path), before
    except (ValueError, OSError) as exc:
        return None, _wolf_error(409, f"{wolt}/wolt/wolf.json is unreadable: {exc}"), None


def _wolf_index(data: dict, name: str) -> int:
    for i, cron in enumerate(data["crons"]):
        if isinstance(cron, dict) and cron.get("name") == name:
            return i
    return -1


def _wolf_names(data: dict) -> set[str]:
    return {c.get("name") for c in data["crons"] if isinstance(c, dict)}


def _wolf_entry(payload: dict) -> dict:
    """The recognised fields, in the order wolf.json has always been written."""
    return {k: payload[k] for k in _WOLF_ENTRY_KEYS
            if payload.get(k) is not None and payload.get(k) != ""}


def _wolf_channels() -> list[str]:
    """The ping channels this lodge can actually deliver on, for a picker to
    offer. Slack needs a notify channel as well as a token: a wolf ping has no
    thread to answer in."""
    ready = {
        "telegram": dotenv_env("TELEGRAM_BOT_TOKEN") and dotenv_env("TELEGRAM_ALLOWED_USERS"),
        "slack": dotenv_env("SLACK_BOT_TOKEN") and dotenv_env("SLACK_NOTIFY_CHANNEL"),
    }
    return [c for c in wolfcore.NOTIFY_CHANNELS if ready[c]]


@app.get("/wolf/crons")
def wolf_crons():
    """Every cron in the lodge, soonest first, with its words and its times.

    Times are ISO 8601 in the lodge's local zone, which is named in `tz`: the
    wolf fires on the clock of the machine the lodge runs on.
    """
    now = wolfcore.now_local()
    crons, errors = wolfcore.load_all(WOLTS_DIR)
    out = [wolfcore.describe(c, c["_owner"], WOLTS_DIR, now) for c in crons]
    far = datetime.max.replace(tzinfo=timezone.utc)
    out.sort(key=lambda c: datetime.fromisoformat(c["next_run"]) if c["next_run"] else far)
    return {
        "tz": wolfcore.local_tz_name(),
        "channels": _wolf_channels(),
        "crons": out,
        "errors": [{"wolt": wolt, "error": error} for wolt, error in errors],
    }


@app.post("/wolf/crons")
def wolf_cron_add(payload: dict | None = Body(None), dry_run: bool = False):
    """Add a cron to a wolt. `name` defaults to a slug of the prompt.

    `?dry_run=1` answers with exactly what would be written — the entry and
    the file before and after — and writes nothing.
    """
    payload = payload or {}
    wolt = payload.get("wolt")
    if error := _wolf_wolt_error(wolt):
        return error
    entry = _wolf_entry(payload)
    now = wolfcore.now_local()
    with wolfcore.wolf_json_lock(WOLTS_DIR, wolt):
        path, data, before = _wolf_read(wolt)
        if path is None:
            return data
        taken = _wolf_names(data)
        if "name" not in entry:
            entry = {"name": wolfcore.unique_name(
                wolfcore.slugify(entry.get("prompt", "")), taken), **entry}
        try:
            wolfcore.validate_entry(entry, now)
        except wolfcore.CronError as exc:
            return _wolf_error(400, str(exc), exc.field)
        if entry["name"] in taken:
            return _wolf_error(409, f"{wolt} already has a cron named '{entry['name']}'", "name")
        data["crons"].append(entry)
        after = wolfcore.dump_wolf_json(data)
        if dry_run:
            return {"dry_run": True, "wolt": wolt, "entry": entry,
                    "before": before, "after": after}
        wolfcore.atomic_write(path, after)
    print(f"[wolf] added {wolt}/{entry['name']}")
    return JSONResponse(
        wolfcore.describe(entry, wolt, WOLTS_DIR, now), status_code=201)


def _wolf_find(wolt: str, name: str):
    """(path, data, index) of an existing cron, or (None, error response, None)."""
    if error := _wolf_wolt_error(wolt):
        return None, error, None
    path, data, _before = _wolf_read(wolt)
    if path is None:
        return None, data, None
    index = _wolf_index(data, name)
    if index < 0:
        return None, _wolf_error(404, f"{wolt} has no cron named '{name}'", "name"), None
    return path, data, index


@app.put("/wolf/crons/{wolt}/{name}")
def wolf_cron_update(wolt: str, name: str, payload: dict | None = Body(None)):
    """Change a cron in place: any of schedule | at (switching kind is fine),
    prompt, notify, catch_up — and `wolt` to move it to another wolt, its
    last-run stamp going with it. Keys this API does not know are kept.
    """
    payload = payload or {}
    if payload.get("schedule") and payload.get("at"):
        return _wolf_error(400, "give exactly one of schedule (recurring) or at (one-off)",
                           "schedule")
    target = payload.get("wolt") or wolt
    if error := _wolf_wolt_error(wolt) or _wolf_wolt_error(target):
        return error
    # Two files, two locks, always taken in the same order.
    locks = sorted({wolt, target})
    with contextlib.ExitStack() as stack:
        for held in locks:
            stack.enter_context(wolfcore.wolf_json_lock(WOLTS_DIR, held))
        path, data, index = _wolf_find(wolt, name)
        if path is None:
            return data
        entry = dict(data["crons"][index])
        if entry.get("notify"):  # an old free-text notify is written back as its channel
            entry["notify"] = wolfcore.notify_channel(entry["notify"])
        for kind, other in (("schedule", "at"), ("at", "schedule")):
            if payload.get(kind):
                entry[kind] = payload[kind]
                entry.pop(other, None)
        if "prompt" in payload:
            entry["prompt"] = payload["prompt"]
        for optional in ("notify", "catch_up"):
            if optional in payload:
                if payload[optional] is None or payload[optional] == "":
                    entry.pop(optional, None)
                else:
                    entry[optional] = payload[optional]
        try:
            wolfcore.validate_entry(entry, wolfcore.now_local())
        except wolfcore.CronError as exc:
            return _wolf_error(400, str(exc), exc.field)

        if target == wolt:
            data["crons"][index] = entry
            wolfcore.atomic_write(path, wolfcore.dump_wolf_json(data))
        else:
            target_path, target_data, _before = _wolf_read(target)
            if target_path is None:
                return target_data
            if name in _wolf_names(target_data):
                return _wolf_error(409, f"{target} already has a cron named '{name}'", "name")
            target_data["crons"].append(entry)
            wolfcore.atomic_write(target_path, wolfcore.dump_wolf_json(target_data))
            del data["crons"][index]
            wolfcore.atomic_write(path, wolfcore.dump_wolf_json(data))
            wolfcore.move_last_run(WOLTS_DIR, wolt, name, target, name)
    print(f"[wolf] updated {wolt}/{name}" + (f" → {target}" if target != wolt else ""))
    return wolfcore.describe(entry, target, WOLTS_DIR, wolfcore.now_local())


@app.delete("/wolf/crons/{wolt}/{name}")
def wolf_cron_delete(wolt: str, name: str):
    """Remove a cron, and its last-run stamp with it."""
    if error := _wolf_wolt_error(wolt):
        return error
    with wolfcore.wolf_json_lock(WOLTS_DIR, wolt):
        path, data, index = _wolf_find(wolt, name)
        if path is None:
            return data
        del data["crons"][index]
        wolfcore.atomic_write(path, wolfcore.dump_wolf_json(data))
    wolfcore.forget_last_run(WOLTS_DIR, wolt, name)
    print(f"[wolf] deleted {wolt}/{name}")
    return {"deleted": True, "wolt": wolt, "name": name}


@app.post("/wolf/crons/{wolt}/{name}/fire")
def wolf_cron_fire(wolt: str, name: str):
    """Run a cron now. Its schedule and last-run stamp are untouched; the
    journal records it as a `manual` event. Same in-process session start as
    the lodge's own spawn route, not an HTTP call back into this server."""
    path, data, index = _wolf_find(wolt, name)
    if path is None:
        return data
    entry = data["crons"][index]
    try:
        result = start_session(
            wolt=wolt,
            prompt=entry.get("prompt", ""),
            routing={"adapter": "lodge"},
        )
    except Exception as exc:
        wolfcore.append_journal(WOLTS_DIR, name, "manual", owner=wolt, error=str(exc))
        status = 403 if isinstance(exc, PermissionError) else 500
        return _wolf_error(status, str(exc))
    session, url = result.get("name"), result.get("url")
    wolfcore.append_journal(WOLTS_DIR, name, "manual", owner=wolt, session=session, link=url)
    print(f"[wolf] manual run {wolt}/{name} → {session}")
    return {"session": session, "url": url}


# --- Harnesses ---
# The agent engine a wolt runs on (claude, codex, …). Pickers/badges read
# /harnesses; the two POSTs set the lodge default and per-wolt overrides.

@app.get("/harnesses")
async def list_harnesses():
    """Registered engines (id, label, emoji, per-tier models) + lodge default."""
    return {"default": get_default_harness(), "harnesses": harness_metadata()}


@app.get("/settings/session-expiry")
async def get_session_expiry_setting():
    return {"idle_timeout_seconds": get_idle_timeout()}


@app.post("/settings/session-expiry")
async def set_session_expiry_setting(request: Request):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    if set(body) != {"idle_timeout_seconds"}:
        return JSONResponse({"error": "idle_timeout_seconds required"}, status_code=400)
    value = body.get("idle_timeout_seconds")
    try:
        saved = set_idle_timeout(value)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return {"ok": True, "idle_timeout_seconds": saved}


@app.get("/onboarding/status")
async def get_onboarding_status():
    """First-run UI state, independent of every harness's authentication."""
    await asyncio.to_thread(apply_default_harness_from_env)
    return onboarding_status()


@app.post("/onboarding/harness")
async def choose_onboarding_harness(request: Request):
    """Choose the lodge default and complete the first-open prompt."""
    body = await request.json()
    name = (body.get("harness") or "").strip()
    if name not in HARNESSES:
        return JSONResponse({"error": f"unknown harness: {name}"}, status_code=400)
    try:
        select_onboarding_harness(name)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    await asyncio.to_thread(install_starter_seed)
    return {"ok": True, "default": name, **onboarding_status()}


@app.post("/harness/default")
async def set_harness_default(request: Request):
    """Set the lodge-wide default engine (woltspace.json harness.default)."""
    body = await request.json()
    name = (body.get("harness") or "").strip()
    if name not in HARNESSES:
        return JSONResponse({"error": f"unknown harness: {name}"}, status_code=400)
    try:
        set_default_harness(name)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return {"ok": True, "default": name}


@app.post("/harness/tiers")
async def set_harness_tiers(request: Request):
    """Set an engine's default model per tier (woltspace.json harness.models)."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    if not isinstance(body, dict) or set(body) != {"harness", "tiers"}:
        return JSONResponse({"error": "harness and tiers required"}, status_code=400)
    harness = body.get("harness")
    if not isinstance(harness, str):
        return JSONResponse({"error": "harness must be a string"}, status_code=400)
    try:
        saved = set_tier_defaults(harness.strip(), body.get("tiers"))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return {"ok": True, "harness": harness.strip(), "models": saved}


def _wolt_settings_path(name: str) -> tuple[str, Path]:
    safe = "".join(c for c in name if c.isalnum() or c in "-_")
    if not safe or safe != name:
        raise ValueError("invalid wolt name")
    return safe, WOLTS_DIR / safe / "wolt" / "wolt.json"


def _load_wolt_settings(name: str) -> tuple[str, Path, dict]:
    safe, wolt_json = _wolt_settings_path(name)
    if not wolt_json.exists():
        raise FileNotFoundError(f"wolt not found: {safe}")
    try:
        cfg = json.loads(wolt_json.read_text())
    except (json.JSONDecodeError, OSError):
        raise RuntimeError("wolt.json unreadable")
    if not isinstance(cfg, dict):
        raise RuntimeError("wolt.json unreadable")
    return safe, wolt_json, cfg


def _wolt_settings_response(safe: str, cfg: dict) -> dict:
    harness = cfg.get("harness") or get_default_harness()
    creature = cfg.get("type") or "raccoon"
    pinned_model = cfg.get("model") or ""
    model = pinned_model if is_valid_model(harness, pinned_model) else creature_model(harness, creature)
    return {
        "wolt": safe,
        "harness": harness,
        "model": model,
        "configured": {"harness": cfg.get("harness"), "model": cfg.get("model")},
        "display_name": cfg.get("display_name") or "",
        "look": cfg.get("look") or {},
        "applies": "next session",
        "note": "Applies from the next session.",
    }


def _apply_display_name(cfg: dict, safe: str, value: object) -> None:
    """Rename what people read. The folder name (the slug) never changes here."""
    from wolts import WOLT_DISPLAY_NAME_MAX, clean_display_name

    if value is not None and not isinstance(value, str):
        raise ValueError("display_name must be a string")
    shown = clean_display_name(value or "")
    if len(shown) > WOLT_DISPLAY_NAME_MAX:
        raise ValueError(f"name must be {WOLT_DISPLAY_NAME_MAX} characters or less")
    if not shown or shown == safe:
        cfg.pop("display_name", None)
    else:
        cfg["display_name"] = shown


# A wolt's look: how surfaces draw it (its hat, for now). Flair only, never
# behaviour. The value is an id the surface knows ("beret"); a surface that
# doesn't know one draws the plain sprite, so ids can come and go freely.
_LOOK_KEYS = {"hat"}
_LOOK_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")


def _apply_look(cfg: dict, value: object) -> None:
    if value is None or value == {}:  # no look at all: back to the plain sprite
        cfg.pop("look", None)
        return
    if not isinstance(value, dict) or not set(value).issubset(_LOOK_KEYS):
        raise ValueError(f"look must be an object with {', '.join(sorted(_LOOK_KEYS))} only")
    look = dict(cfg.get("look") or {})
    for key, item in value.items():
        if item in (None, ""):
            look.pop(key, None)
        elif isinstance(item, str) and _LOOK_ID.fullmatch(item):
            look[key] = item
        else:
            raise ValueError(f"look.{key} must be a short lowercase id like 'beret'")
    if look:
        cfg["look"] = look
    else:
        cfg.pop("look", None)


def _update_wolt_settings(name: str, body: dict) -> dict:
    if not body or not set(body).issubset({"harness", "model", "display_name", "look"}):
        raise ValueError("body must contain harness, model, display_name and/or look only")
    safe, path = _wolt_settings_path(name)
    try:
        with edit_json(path, allow_missing=False) as cfg:
            # Validate everything before the single write on context exit.
            if "display_name" in body:
                _apply_display_name(cfg, safe, body["display_name"])
            if "look" in body:
                _apply_look(cfg, body["look"])
            if set(body) <= {"display_name", "look"}:
                result = _wolt_settings_response(safe, cfg)
                result.update({"ok": True, "applies": "now", "note": "Renamed." if "display_name" in body else "Saved."})
                return result
            requested_harness = body.get("harness", cfg.get("harness"))
            if requested_harness in (None, ""):
                chosen_harness = get_default_harness()
                pin_harness = None
            elif isinstance(requested_harness, str) and requested_harness in HARNESSES:
                chosen_harness = requested_harness
                pin_harness = requested_harness
            else:
                raise ValueError(f"unknown harness: {requested_harness}")
            creature = cfg.get("type") or "raccoon"
            harness_changed = "harness" in body and chosen_harness != (cfg.get("harness") or get_default_harness())
            tier_model = creature_model(chosen_harness, creature)
            if "model" in body:
                requested_model = body.get("model")
                model_is_tier_default = requested_model in (None, "")
            elif harness_changed:
                requested_model = tier_model
                model_is_tier_default = True
            else:
                requested_model = cfg.get("model") or tier_model
                model_is_tier_default = not cfg.get("model")
            valid = [entry["id"] for entry in model_catalog(chosen_harness)]
            if requested_model in (None, ""):
                chosen_model = tier_model
                pin_model = None
            elif (model_is_tier_default
                  or (isinstance(requested_model, str)
                      and is_valid_model(chosen_harness, requested_model))):
                chosen_model = requested_model
                pin_model = requested_model
            else:
                raise ValueError(
                    f"model {requested_model!r} is not valid for {chosen_harness}; "
                    f"valid options: {', '.join(valid)}"
                )
            if pin_harness is None:
                cfg.pop("harness", None)
            else:
                cfg["harness"] = pin_harness
            if pin_model is None:
                cfg.pop("model", None)
            else:
                cfg["model"] = pin_model
            result = _wolt_settings_response(safe, cfg)
            result.update({"ok": True, "harness": chosen_harness, "model": chosen_model})
            return result
    except FileNotFoundError:
        raise FileNotFoundError(f"wolt not found: {safe}") from None


# --- Creatures ---
# The lodge's custom creatures (creature_types). Every write goes through
# these routes, so the woltspace CLI and the creatures skill share one
# validated path, the same way the wolf's crons do.

def _creatures_payload() -> dict:
    from creature_types import SIZES, custom_creatures, wolts_using

    custom = custom_creatures()
    return {
        "sizes": [{"id": size, "emoji": creature_emoji(size)} for size in SIZES],
        "custom": [
            {"id": cid, **entry, "wolts": wolts_using(cid, WOLTS_DIR)}
            for cid, entry in sorted(custom.items())
        ],
    }


@app.get("/creatures")
def list_creatures():
    return _creatures_payload()


@app.post("/creatures")
async def add_creature(request: Request):
    from creature_types import add_custom

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    entry = dict(body)
    cid = entry.pop("id", None)
    try:
        clean = await asyncio.to_thread(add_custom, cid, entry)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return {"ok": True, "id": cid, **clean}


@app.delete("/creatures/{cid}")
async def remove_creature(cid: str):
    from creature_types import remove_custom

    try:
        await asyncio.to_thread(remove_custom, cid)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return {"ok": True, "id": cid}


def _assign_creature(name: str, new_type: object) -> dict:
    """Change only a wolt's creature type. Its own harness, model and role pins
    are kept and reported, and the change applies from its next session: a
    running session keeps the model it was spawned with (see resume_session)."""
    from creature_types import SIZES, is_custom
    from wolts import SINGLETON_TYPES

    safe, path = _wolt_settings_path(name)
    # Lodge lock first: removing a creature checks no wolt is one under it.
    with settings_lock(WOLTS_DIR / "woltspace.json"), settings_lock(path):
        try:
            with edit_json(path, allow_missing=False) as cfg:
                old_type = cfg.get("type") or "rodent"
                if not isinstance(new_type, str) or not new_type:
                    raise ValueError("type is required")
                if old_type in SINGLETON_TYPES:
                    raise ValueError(f"{safe} is the lodge's {old_type}; its creature does not change here")
                if new_type not in SIZES and not is_custom(new_type):
                    raise ValueError("type must be otter, beaver, raccoon, or a custom creature")
                cfg["type"] = new_type
        except FileNotFoundError:
            raise FileNotFoundError(f"wolt not found: {safe}") from None
        # Under the same locks: two assignments must leave the site with the
        # emoji of the one that wrote wolt.json last.
        site_emoji = _follow_site_emoji(safe, old_type, new_type)
    kept = {k: cfg[k] for k in ("harness", "model", "role") if cfg.get(k)}
    result = _wolt_settings_response(safe, cfg)
    result.update({
        "ok": True, "type": new_type, "previous_type": old_type,
        "emoji": creature_emoji(new_type), "kept": kept, "site_emoji_updated": site_emoji,
    })
    return result


def _follow_site_emoji(wolt: str, old_type: str, new_type: str) -> bool:
    """A starter site.json carries a copy of the creature's emoji. When it is
    still that copy, it follows the new creature; a wolt's own choice stays."""
    site_json = WOLTS_DIR / wolt / "wolt" / "site" / "site.json"
    try:
        with settings_lock(site_json):
            site = load_json_for_write(site_json, allow_missing=False)
            tokens = site.get("tokens")
            if not isinstance(tokens, dict) or tokens.get("emoji") != creature_emoji(old_type):
                return False
            tokens["emoji"] = creature_emoji(new_type)
            write_text_atomic(site_json, json.dumps(site, ensure_ascii=False) + "\n")
            return True
    except (FileNotFoundError, SettingsCorruptError, OSError):
        return False


@app.post("/wolts/{name}/creature")
async def assign_creature(name: str, request: Request):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    if not isinstance(body, dict) or set(body) != {"type"}:
        return JSONResponse({"error": "body must be {\"type\": ...}"}, status_code=400)
    try:
        return await asyncio.to_thread(_assign_creature, name, body["type"])
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        return _wolt_settings_error(exc)


def _wolt_settings_error(exc: Exception) -> JSONResponse:
    if isinstance(exc, FileNotFoundError):
        return JSONResponse({"error": str(exc)}, status_code=404)
    if isinstance(exc, ValueError):
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"error": str(exc)}, status_code=500)


@app.get("/wolts/{name}/settings")
async def get_wolt_settings(name: str):
    try:
        safe, _path, cfg = _load_wolt_settings(name)
        return _wolt_settings_response(safe, cfg)
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        return _wolt_settings_error(exc)


@app.patch("/wolts/{name}/settings")
async def patch_wolt_settings(name: str, request: Request):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    try:
        return _update_wolt_settings(name, body)
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        return _wolt_settings_error(exc)


@app.post("/wolts/{name}/harness")
async def set_wolt_harness(name: str, request: Request):
    """Compatibility alias for the atomic settings writer."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    if not isinstance(body, dict) or set(body) != {"harness"}:
        return JSONResponse({"error": "harness is required"}, status_code=400)
    try:
        result = _update_wolt_settings(name, body)
        result["pinned"] = body["harness"] not in (None, "")
        return result
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        return _wolt_settings_error(exc)


# --- Archive, unarchive and delete a wolt ---
# The file work is wolt_archive's. These routes only call it, off the event
# loop: deleting a big folder takes a while.

async def _archive_call(action, name: str):
    try:
        return await asyncio.to_thread(action, name, wolts_dir=WOLTS_DIR)
    except wolt_archive.ArchiveError as exc:
        return JSONResponse({"error": exc.message, **exc.extra}, status_code=exc.status)


@app.get("/wolts/archived")
async def archived_wolts():
    return await asyncio.to_thread(wolt_archive.list_archived_wolts, wolts_dir=WOLTS_DIR)


@app.post("/wolts/{name}/archive")
async def archive_wolt(name: str):
    return await _archive_call(wolt_archive.archive_wolt, name)


@app.post("/wolts/archived/{name}/unarchive")
async def unarchive_wolt(name: str):
    return await _archive_call(wolt_archive.unarchive_wolt, name)


@app.delete("/wolts/archived/{name}")
async def delete_archived_wolt(name: str):
    return await _archive_call(wolt_archive.delete_archived_wolt, name)


# --- Runtime capabilities and repository-scoped Auto consent ---

@app.get("/runtime/capabilities")
async def runtime_capabilities():
    context = RuntimeContext.from_env()
    default_harness = get_default_harness()
    return {
        "isolation": context.isolation,
        "supports_host_workdirs": context.isolation == "host",
        "default_execution_policy": (
            default_mode(context.isolation, False,
                         get_default_level(default_harness, context.isolation))
        ),
        "policy_version": POLICY_VERSION,  # the host grant's
        "record_version": RECORD_VERSION,
        "levels": levels(context.isolation),
        "default_harness": default_harness,  # what a new wolt runs on
    }


def _auto_target(body: dict) -> SessionTarget:
    return SessionTarget.resolve(
        str(body.get("wolt_id") or body.get("wolt") or ""),
        body.get("workdir"),
        wolts_dir=WOLTS_DIR,
    )


@app.post("/auto-grants/check")
async def auto_grant_check(request: Request):
    body = await request.json()
    try:
        target = _auto_target(body)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    grant = AutoGrantStore(WOLTS_DIR).find(target)
    return {
        "approved": grant is not None,
        "target": target.to_record(),
        "grant": grant.to_record() if grant else None,
    }


@app.post("/auto-grants/grant")
async def auto_grant_create(request: Request):
    body = await request.json()
    try:
        target = _auto_target(body)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    canonical = str(target.canonical_workdir)
    if body.get("confirm") != canonical:
        return JSONResponse(
            {
                "error": "Auto consent must confirm the exact canonical directory",
                "canonical_workdir": canonical,
            },
            status_code=400,
        )
    grant = AutoGrantStore(WOLTS_DIR).grant(target)
    return {"ok": True, "grant": grant.to_record()}


@app.post("/auto-grants/revoke")
async def auto_grant_revoke(request: Request):
    body = await request.json()
    try:
        target = _auto_target(body)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    revoked = AutoGrantStore(WOLTS_DIR).revoke(target)
    return {"ok": True, "revoked": revoked, "target": target.to_record()}


# --- Apps ---
# Centralized app management. Uses woltspace.json manifests.
# App names are globally unique. Keeper (owning wolt) is in woltspace.json.

_APP_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$")


def _invalid_app_name(name: str) -> JSONResponse | None:
    if not _APP_NAME_RE.fullmatch(name):
        return JSONResponse({"error": "invalid app name"}, status_code=400)
    return None

@app.get("/tunnel")
async def tunnel_status():
    """Describe the lodge tunnel, and how far apps reach through it, without exposing credentials or process state."""
    url = tunnel_mgr.get_tunnel_url()
    return {"mode": tunnel_mgr.get_tunnel_mode() if url else "off", "url": url or "", **_apps_reach(),
            "private_names": sorted(_extra_hostnames())}

@app.get("/apps")
async def list_apps_api():
    """List all apps that have woltspace.json."""
    running = {r["name"]: r for r in running_apps()}
    return [_app_entry(a, running.get(a.name)) for a in discover_apps()]


def _answers_on_cloudflare(app_obj: WoltspaceApp, run_state: dict | None) -> bool:
    """What `cloudflare_on` reports: allowed, and there is a Cloudflare address to answer on."""
    return app_cloudflare_enabled(app_obj) and (
        bool(tunnel_mgr.get_tunnel_domain()) or is_state_sharing(run_state, app_obj))


def _apps_reach() -> dict:
    """What holds for every app alike."""
    import apps

    domain = tunnel_mgr.get_tunnel_domain()
    access_path = access_settings.config_path(WOLTS_DIR)
    access_status = access_settings.status(access_path)
    return {
        "tunnel_domain": domain,
        "access_status": access_status,
        # An app's own address can check a sign-in, so guests can be invited.
        "access_ready": bool(domain and access_status == "ok" and access_settings.cached(access_path).apps_aud),
        "sharing_enabled": apps.SHARING_ENABLED,
    }


_APP_DNS_TTL = 60.0
_app_dns: dict[str, tuple[float, bool | None]] = {}


def _app_dns_ok(entry: dict) -> bool | None:
    """Whether the app's own Cloudflare name is in DNS; None when that is not known, or not asked because the
    app has no such name. It never waits: it answers what was last seen, and once that is a minute old a
    thread looks again for the next caller."""
    host = app_access.dns_host(entry)
    if not host:
        return None
    asked, seen = _app_dns.get(host, (None, None))
    if asked is None or time.monotonic() - asked >= _APP_DNS_TTL:
        _app_dns[host] = (time.monotonic(), seen)  # one look at a time

        def look() -> None:
            _app_dns[host] = (time.monotonic(), app_access.check_dns([host])[host])

        threading.Thread(target=look, daemon=True).start()
    return seen


def _app_entry(app_obj: WoltspaceApp, run_state: dict | None) -> dict:
    """An app's manifest, its running state, and where it answers. `cloudflare` and `tailnet` are
    the switches as written; `cloudflare_on` and `tailnet_on` are what holds now. A quick tunnel
    still running is listed as shared even when the switch is off: its link is open."""
    guests = app_sharing.shares(WOLTS_DIR, app_obj.name)
    sharing = is_state_sharing(run_state, app_obj) or has_live_quick_tunnel(run_state)
    reach = _apps_reach()
    entry = {
        **app_obj.model_dump(),
        **reach,
        "configured_port": app_obj.port,
        "running": run_state is not None,
        "port": run_state["port"] if run_state else None,
        "url": f"/app/{app_obj.name}/",
        "tunnel_url": run_state.get("tunnel_url") if sharing else None,
        "sharing": sharing,
        "cloudflare_on": _answers_on_cloudflare(app_obj, run_state),
        "tailnet_on": _tailnet_app_port(app_obj.name) is not None,
        "guests": len(guests),
        "shares": guests,
        "app_url": f"https://{app_obj.name}.{reach['tunnel_domain']}" if reach["tunnel_domain"] else "",
    }
    return {**entry, "dns_ok": _app_dns_ok(entry)}


@app.get("/apps/{name}")
async def app_detail(name: str):
    """Get a single app's manifest and running state."""
    if invalid := _invalid_app_name(name):
        return invalid
    app_obj = get_app(name)
    if not app_obj:
        return JSONResponse({"error": f"app {name} not found"}, status_code=404)
    running = {r["name"]: r for r in running_apps()}
    return _app_entry(app_obj, running.get(name))


@app.post("/apps/{name}/start")
async def app_start(name: str):
    """Start an app's dev server."""
    if invalid := _invalid_app_name(name):
        return invalid
    try:
        state = await asyncio.to_thread(start_app, name)
        print(f"[apps] started {name} on port {state['port']}")
        return state
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except RuntimeError as e:
        return JSONResponse({"error": str(e)}, status_code=409)
    finally:
        _evict_app_port(name)


@app.post("/apps/{name}/stop")
async def app_stop(name: str):
    """Stop a running app."""
    if invalid := _invalid_app_name(name):
        return invalid
    try:
        was_running = await asyncio.to_thread(stop_app, name)
    except RuntimeError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    finally:
        _evict_app_port(name)
    if was_running:
        print(f"[apps] stopped {name}")
        return {"ok": True, "name": name}
    return JSONResponse({"error": f"{name} is not running"}, status_code=404)


@app.post("/apps/{name}/restart")
async def app_restart(name: str):
    if invalid := _invalid_app_name(name):
        return invalid
    try:
        return await asyncio.to_thread(restart_app, name)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except RuntimeError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    finally:
        _evict_app_port(name)


@app.get("/apps/{name}/logs")
async def app_logs(name: str, tail: int = 200, stream: bool = False):
    if invalid := _invalid_app_name(name):
        return invalid
    if not get_app(name):
        return JSONResponse({"error": f"app {name} not found"}, status_code=404)
    tail = max(1, min(tail, 2000))
    path = app_log_file(name)

    def read_tail() -> list[str]:
        try:
            with path.open("rb") as handle:
                handle.seek(0, 2)
                size = handle.tell()
                handle.seek(max(0, size - 65536))
                chunk = handle.read(65536)
            return chunk.decode("utf-8", errors="replace").splitlines()[-tail:]
        except FileNotFoundError:
            return []

    if not stream:
        return {"name": name, "lines": read_tail()}

    async def events():
        position = path.stat().st_size if path.exists() else 0
        for line in read_tail():
            yield f"data: {json.dumps(line)}\n\n"
        while True:
            await asyncio.sleep(1)
            if not path.exists():
                continue
            size = path.stat().st_size
            if size < position:
                position = 0
            if size == position:
                yield ": keepalive\n\n"
                continue
            with path.open("r", errors="replace") as handle:
                handle.seek(position)
                chunk = handle.read()
                position = handle.tell()
            for line in chunk.splitlines():
                yield f"data: {json.dumps(line)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@app.put("/apps/{name}")
async def app_update(name: str, request: Request):
    if invalid := _invalid_app_name(name):
        return invalid
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "JSON object body required"}, status_code=400)
    if set(body) != {"keeper"}:
        return JSONResponse({"error": "keeper is the only editable field"}, status_code=400)
    keeper = body.get("keeper")
    known = {w["dir"] for w in _configured_wolts()}
    if not isinstance(keeper, str) or keeper not in known:
        return JSONResponse({"error": "keeper must name an existing wolt"}, status_code=400)
    try:
        return set_app_keeper(name, keeper).model_dump()
    except SettingsCorruptError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)


@app.post("/apps/{name}/tailnet")
async def app_tailnet(name: str, request: Request):
    """Turn an app on or off for the lodge's opted-in names. Body: {"on": true|false}."""
    global _tailnet_apps_kept
    if invalid := _invalid_app_name(name):
        return invalid
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
        return JSONResponse({"error": 'JSON body {"on": true|false} required'}, status_code=400)
    try:
        updated = await asyncio.to_thread(set_app_tailnet, name, body["on"], _reserved_app_ports())
    except SettingsCorruptError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except RuntimeError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    finally:
        _tailnet_apps_kept = None
    print(f"[apps] {name} {'on' if updated.tailnet else 'off'} for opted-in names")
    return {"ok": True, "name": name, "tailnet": updated.tailnet, "port": updated.port}


@app.post("/apps/{name}/cloudflare")
async def app_cloudflare(name: str, request: Request):
    """Turn an app on or off for the lodge's Cloudflare address. Body: {"on": true|false}."""
    if invalid := _invalid_app_name(name):
        return invalid
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
        return JSONResponse({"error": 'JSON body {"on": true|false} required'}, status_code=400)
    try:
        updated = await asyncio.to_thread(set_app_cloudflare, name, body["on"])
    except SettingsCorruptError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except RuntimeError as exc:  # refused, or its quick tunnel would not stop
        return JSONResponse({"error": str(exc)}, status_code=409)
    finally:
        _evict_app_port(name)
    print(f"[apps] {name} {'on' if updated.cloudflare else 'off'} for Cloudflare")
    return {"ok": True, "name": name, "cloudflare": updated.cloudflare,
            "cloudflare_on": _answers_on_cloudflare(updated, await asyncio.to_thread(running_app, name)),
            "public": updated.public}


@app.post("/apps/{name}/share")
async def app_share(name: str):
    """Start a cloudflared tunnel to the app port and return the public URL."""
    if invalid := _invalid_app_name(name):
        return invalid
    import asyncio
    try:
        # share_app blocks (polls cloudflared log up to 30s) — run in thread
        result = await asyncio.to_thread(share_app, name)
        print(f"[apps] shared {name} at {result['tunnel_url']}")
        return result
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except AppPolicyError as e:
        return JSONResponse({"error": str(e)}, status_code=409)
    except RuntimeError as e:
        return JSONResponse({"error": str(e)}, status_code=503)
    finally:
        _evict_app_port(name)


@app.get("/apps/{name}/shares")
async def app_shares(name: str, cloudflare: bool = False):
    """Who is invited; with `?cloudflare=1` also what Cloudflare does with them. It is asked, nothing changes."""
    if invalid := _invalid_app_name(name):
        return invalid
    listed = {"app": name, "shares": await asyncio.to_thread(app_sharing.shares, WOLTS_DIR, name)}
    if cloudflare:
        listed["cloudflare"] = await asyncio.to_thread(app_sharing.at_cloudflare, WOLTS_DIR, name)
    return listed


@app.put("/apps/{name}/shares")
async def app_set_shares(name: str, payload: dict = Body(...)):
    """Change who is invited to an app, in the lodge's list and at Cloudflare in one step. Body: one of
    {"add": entry}, {"remove": entry}, {"shares": [entries]} or {"sync": true} (Cloudflare only), and
    "lodge_only": true for an owner who keeps Cloudflare's rules by hand."""
    if invalid := _invalid_app_name(name):
        return invalid
    asked = [key for key in ("add", "remove", "shares", "sync") if key in payload]
    kind = {"add": str, "remove": str, "shares": list, "sync": bool}
    if len(asked) != 1 or not isinstance(payload[asked[0]], kind[asked[0]]) or payload[asked[0]] is False:
        return JSONResponse({"error": "send one of add, remove (an entry), shares (a list) or sync (true)"},
                            status_code=422)
    value, lodge_only = payload[asked[0]], payload.get("lodge_only") is True

    def store() -> tuple[list[str], str, str]:
        listed, app_obj = set(app_sharing.shares(WOLTS_DIR, name)), get_app(name)
        wanted = {app_sharing.normalize(entry) for entry in value} if asked == ["shares"] else set()
        add = {value} if asked == ["add"] else wanted - listed
        remove = {value} if asked == ["remove"] else listed - wanted if asked == ["shares"] else set()
        # Taking a guest off stays allowed, for a removed app's leftover list too.
        if app_obj is None and (add or asked == ["sync"]):
            raise LookupError(f"App {name} not found")
        if add and app_obj.cloudflare is False:
            raise AppPolicyError(f"{name} is Local only. Turn Cloudflare on first (woltspace app access {name} --cloudflare).")
        if asked == ["sync"]:
            app_sharing.sync(WOLTS_DIR)
            return sorted(listed), "", ""
        return app_sharing.change(WOLTS_DIR, name, add=add, remove=remove, lodge_only=lodge_only)

    try:
        stored, warning, login_check = await asyncio.to_thread(store)
    except LookupError as exc:
        return JSONResponse({"error": str(exc.args[0])}, status_code=404)
    except AppPolicyError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    except CloudflareError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409 if isinstance(exc, NotReady) else 502)
    except (ValueError, OSError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)
    finally:
        _evict_app_port(name)
    domain = tunnel_mgr.get_tunnel_domain()
    return {"ok": True, "app": name, "shares": stored, "guests": len(stored),
            "url": f"https://{name}.{domain}" if domain else "", "warning": warning,
            **({"login_check": login_check} if login_check else {})}


@app.post("/apps/{name}/unshare")
async def app_unshare(name: str):
    """Stop the cloudflared tunnel for an app."""
    if invalid := _invalid_app_name(name):
        return invalid
    try:
        was_sharing = unshare_app(name)
    finally:
        _evict_app_port(name)
    if was_sharing:
        print(f"[apps] unshared {name}")
        return {"ok": True, "name": name}
    return JSONResponse({"error": f"{name} has no active tunnel"}, status_code=404)


@app.post("/apps/unshare-all")
async def app_unshare_all():
    """Panic button — stop ALL app tunnels."""
    try:
        unshared = unshare_all_apps()
    finally:
        _evict_app_port()
    print(f"[apps] unshare-all: stopped {len(unshared)} tunnels: {unshared}")
    return {"ok": True, "unshared": unshared}


# --- Session resume ---

@app.post("/sessions/{name}/resume")
async def session_resume(name: str, request: Request):
    """Resume a stopped/orphaned session by name."""
    safe = "".join(c for c in name if c.isalnum() or c in "-_")
    # A missing, invalid or non-object body (an editor plugin's `[]`) means
    # no prompt; it must not 500 before the resume is even tried.
    try:
        body = await request.json()
    except ValueError:
        body = None
    prompt = body.get("prompt", "") if isinstance(body, dict) else ""
    try:
        # resume_session polls the process table for up to 12s waiting for the
        # relaunched agent — a synchronous wait. Called inline it would freeze
        # every other request, the /tui socket and viewport livereload for the
        # whole resume, so it runs in a thread (same shape as app_share).
        result = await asyncio.to_thread(resume_session, safe, prompt)
        print(f"[sessions/resume] {safe} → {result.get('status')}")
        return result
    except ResumeUnavailable as e:
        # Nothing to replay. Retrying will never help, so say so rather than
        # letting the caller loop on a wake that cannot happen.
        print(f"[sessions/resume] {safe} → unavailable: {e}")
        return JSONResponse({"error": str(e)}, status_code=409)
    except ResumeFailed as e:
        # We relaunched and no agent came up. The message names what to look
        # at; the TUI prints it verbatim instead of "won't stir".
        print(f"[sessions/resume] {safe} → failed: {e}")
        return JSONResponse({"error": str(e)}, status_code=502)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@app.post("/sessions/{name}/stop")
async def session_stop(name: str):
    """Stop a running session — kill tmux, mark as stopped."""
    safe = "".join(c for c in name if c.isalnum() or c in "-_")
    try:
        result = stop_session(safe)
        print(f"[sessions/stop] {safe} → stopped (was_alive={result.get('was_alive')})")
        return result
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


# --- Wolt Sites ---
# Each wolt has a persistent site at wolt/site/. Served via livereload.
# Sites auto-start when a session begins outside an app context.

@app.get("/sites")
async def list_sites_api():
    """List all wolt sites (any wolt with a site dir)."""
    found = []
    for wolt_dir in sorted(WOLTS_DIR.iterdir()):
        if not wolt_dir.is_dir() or wolt_dir.name.startswith("."):
            continue
        if (wolt_dir / "wolt" / "site").is_dir():
            found.append({"wolt": wolt_dir.name, "url": f"/wolt/{wolt_dir.name}/site/"})
    return found


@app.get("/sites/{wolt_name}")
async def site_detail(wolt_name: str):
    """Get a wolt's site state."""
    sdir = site_dir(wolt_name)
    return {
        "wolt": wolt_name,
        "url": f"/wolt/{wolt_name}/site/",
        "dir_exists": sdir.exists(),
    }


@app.api_route("/wolt/{wolt_name}/site/{path:path}", methods=["GET", "HEAD"])
@app.api_route("/wolt/{wolt_name}/site", methods=["GET", "HEAD"])
async def serve_wolt_site(wolt_name: str, request: Request, path: str = ""):
    """Serve a wolt's site directly from disk, injecting the livereload script."""
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", wolt_name):
        return JSONResponse({"error": "invalid wolt name"}, status_code=400)

    wolt_dir = WOLTS_DIR / wolt_name
    if not wolt_dir.exists():
        # Self-refresh: the viewport can load this URL before the wolt dir
        # exists (first-boot race) — recover without a manual refresh.
        return HTMLResponse(
            f"<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head>"
            f"<body>Wolt {wolt_name} not found"
            f"<script>setTimeout(()=>location.reload(), 2000)</script></body></html>",
            status_code=404,
        )

    # HTTP GET stays read-only. Session creation/resume owns site scaffolding;
    # merely requesting a guessed wolt URL must never create files.
    sdir = site_dir(wolt_name)
    if not sdir.is_dir():
        return PlainTextResponse("Site not found", status_code=404)

    target = _contained_path(sdir, path)
    if target is None:
        return PlainTextResponse("Not found", status_code=404)

    if target.is_dir():
        # Canonicalize directory URLs to a trailing slash so relative
        # links inside index.html resolve against the directory.
        if not request.url.path.endswith("/"):
            return RedirectResponse(request.url.path + "/", status_code=308)
        # A site with no home page yet lands on the wolt's About page, which
        # the lodge renders from identity.md - a real page from minute zero.
        if not path and not (target / "index.html").is_file():
            return RedirectResponse(f"/wolt/{wolt_name}/_/", status_code=307)
        target = _contained_path(sdir, f"{path}/index.html" if path else "index.html")
    if target is None or not target.is_file():
        return PlainTextResponse("Not found", status_code=404)

    if target.suffix in (".html", ".htm"):
        text = target.read_text(encoding="utf-8", errors="replace")
        # Inject the reload script using a wolt-scoped WS path
        reload_script = (
            '<script>(function(){'
            'var p=location.protocol==="https:"?"wss:":"ws:";'
            f'function c(){{var ws=new WebSocket(p+"//"+location.host+"/wolt/{wolt_name}/site/livereload");'
            'ws.onmessage=function(){location.reload()};'
            'ws.onclose=function(){setTimeout(c,3000)}}'
            'c()})()</script>'
        )
        if '</body>' in text:
            text = text.replace('</body>', reload_script + '</body>')
        else:
            text += reload_script
        # The site shell: nav drawer + built-in pages, owned by the lodge and
        # skinned by the wolt's site.json. See container/lib/site_shell.py.
        site_cfg = load_site_config(sdir)
        if shell_wanted(site_cfg, text):
            text = inject_shell(text, shell_manifest(wolt_name, wolt_dir, sdir, site_cfg))
        # "Ask in thread": a selection opens the Lodge page's chat in a drawer (lodge-selection.js).
        if lodge_page.running() and lodge_chat_wanted(WOLTS_DIR, site_cfg, text):
            text = inject_lodge_selection(text, wolt_name)
        return HTMLResponse(
            text, headers={"Cache-Control": "no-cache, no-store, must-revalidate"}
        )
    return FileResponse(
        target, headers={"Cache-Control": "no-cache, no-store, must-revalidate"}
    )


_WOLT_NAME_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]*")
_BUILTIN_TABS = ("about", "memory", "settings")


def _builtin_wolt_dir(wolt_name: str) -> Path | None:
    if not _WOLT_NAME_RE.fullmatch(wolt_name):
        return None
    wolt_dir = WOLTS_DIR / wolt_name
    return wolt_dir if (wolt_dir / "wolt").is_dir() else None


@app.get("/wolt/{wolt_name}/_/memory.json")
async def wolt_builtin_memory(wolt_name: str):
    """The boot files for the built-in Memory page, windowed like a session boot."""
    wolt_dir = _builtin_wolt_dir(wolt_name)
    if wolt_dir is None:
        return JSONResponse({"error": "no such wolt"}, status_code=404)
    return JSONResponse(memory_payload(wolt_dir), headers={"Cache-Control": "no-store"})


@app.get("/wolt/{wolt_name}/_/manifest.json")
async def wolt_builtin_manifest(wolt_name: str):
    """What the shell draws: public wolt fields, site.json look, the page tree."""
    wolt_dir = _builtin_wolt_dir(wolt_name)
    if wolt_dir is None:
        return JSONResponse({"error": "no such wolt"}, status_code=404)
    return JSONResponse(shell_manifest(wolt_name, wolt_dir, site_dir(wolt_name)),
                        headers={"Cache-Control": "no-store"})


@app.get("/wolt/{wolt_name}/_/")
@app.get("/wolt/{wolt_name}/_/{tab}")
async def wolt_builtin_page(wolt_name: str, tab: str = "about"):
    """About / Memory / Settings: the same page for every wolt, drawn by the lodge."""
    wolt_dir = _builtin_wolt_dir(wolt_name)
    if wolt_dir is None:
        return PlainTextResponse("Not found", status_code=404)
    if tab not in _BUILTIN_TABS:
        return PlainTextResponse("Not found", status_code=404)
    sdir = site_dir(wolt_name)
    site_cfg = load_site_config(sdir)
    manifest = shell_manifest(wolt_name, wolt_dir, sdir, site_cfg, builtin_tab=tab)
    page = (STATIC_DIR / "wolt-shell" / "wolt.html").read_text(encoding="utf-8")
    # The built-in page always needs the manifest; the drawer only when the
    # wolt has not switched the shell off.
    page = page.replace("<!--WOLT_SHELL-->", shell_tags(manifest, drawer=shell_wanted(site_cfg, "")))
    return HTMLResponse(page, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


@app.websocket("/wolt/{wolt_name}/site/livereload")
async def site_livereload_ws(wolt_name: str, ws: WebSocket):
    """Watch a wolt's site dir for changes and push reload via WebSocket."""
    if not _lodge_websocket_request_allowed(ws):
        await ws.close(code=1008)
        return
    from watchfiles import awatch

    sdir = WOLTS_DIR / wolt_name / "wolt" / "site"
    if not sdir.exists():
        await ws.close()
        return
    await ws.accept()
    stop = threading.Event()
    _livereload_stops.add(stop)

    async def _push_reloads():
        try:
            async for _changes in awatch(str(sdir), stop_event=stop,
                                         rust_timeout=_WATCHER_POLL_MS):
                try:
                    await ws.send_text("reload")
                except (WebSocketDisconnect, RuntimeError):
                    return  # the page is gone
        except Exception as exc:
            _livereload_log.warning("livereload of %s's site stopped: %s", wolt_name, _watch_failure(exc))
            with contextlib.suppress(Exception):  # the page may have gone first
                await ws.close(code=1011, reason="file watcher unavailable")

    async def _await_disconnect():
        # Only a disconnect ends this. A client that sends anything at all — a
        # heartbeat, a stray text frame — used to look like one, killing the
        # watcher and leaving the socket open with nothing behind it.
        while True:
            message = await ws.receive()
            if message.get("type") == "websocket.disconnect":
                return

    # Race the watcher against the socket's own receive. That second task is
    # the whole point: uvicorn's shutdown order is signal → close connections →
    # *then* lifespan shutdown, so a handler that only watches files learns
    # about the shutdown after the graceful window it was supposed to fit
    # inside, and gets reported as `Cancel 1 running task(s)`. The disconnect
    # arrives as soon as uvicorn begins shutting down — and equally when the
    # browser simply navigates away.
    watcher = asyncio.create_task(_push_reloads())
    disconnect = asyncio.create_task(_await_disconnect())
    try:
        await asyncio.wait({watcher, disconnect},
                           return_when=asyncio.FIRST_COMPLETED)
    except asyncio.CancelledError:
        pass
    finally:
        # Raising the flag is enough: awatch checks it within `rust_timeout`
        # and its generator finishes on its own. Give it that moment before
        # resorting to cancellation — tearing an async generator out of a
        # to_thread call mid-flight is what turns a tidy close into a
        # CancelledError escaping into whoever opened the socket.
        stop.set()
        _livereload_stops.discard(stop)
        disconnect.cancel()
        with contextlib.suppress(BaseException):
            await asyncio.wait_for(asyncio.shield(watcher), _WATCHER_SETTLE_S)
        watcher.cancel()
        with contextlib.suppress(BaseException):
            await asyncio.gather(watcher, disconnect, return_exceptions=True)


@app.get("/app/{app_name}/{path:path}")
@app.get("/app/{app_name}")
async def serve_app(app_name: str, request: Request, path: str = ""):
    """Serve an app — static fallback only (dist/ or root files when not running).

    When an app is running, the viewport iframe connects directly to the
    app port (no proxy). Accessing /app/{name}/ while it's running
    redirects to the direct port URL so the browser lands on the right origin.
    """
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9_-]*$", app_name):
        return JSONResponse({"error": "invalid app name"}, status_code=400)
    adir = app_dir(app_name)
    if not adir.exists():
        return HTMLResponse(_app_not_found(app_name), status_code=404)

    def refused(why: str) -> HTMLResponse:  # the caller is already in the Lodge, so it may say why
        return _app_gate_page(f"{app_name} can't open here", why, "/", "Go to my Lodge", frame="self")

    # Checked before anything of the app is served, its files while it is stopped included.
    # An app opens where the Lodge was opened, or not at all: never a redirect to another network.
    channel = _request_channel(request.headers.get("host") or "", request.headers)
    app_obj = get_app(app_name)
    tailnet_port = None if channel == "local" else _tailnet_app_port(app_name)
    if channel == "tailnet" and tailnet_port is None:
        return refused(f"{app_name} is off on Tailscale. Turn on Tailscale for {app_name} in Lodge → Apps.")
    if channel == "cloudflare" and not (
            app_obj and app_cloudflare_enabled(app_obj)):
        if tailnet_port is not None:
            return refused(f"{app_name} is off on Cloudflare. It is enabled on Tailscale — open the Lodge from "
                           f"your Tailscale address, or turn on Cloudflare for {app_name} in Lodge → Apps.")
        return refused(f"{app_name} is local-only. Turn on Cloudflare for {app_name} in Lodge → Apps.")

    sub_path = "/" + path if path else "/"

    # When running, redirect to the app's own origin at root. The
    # subdomain_proxy middleware forwards that host to the app's in-container
    # port, so the app always sees itself at the root of its own hostname —
    # identical behavior in a browser, the PWA, the desktop shell, and through
    # the tunnel. We never redirect to the raw app port: it isn't published to
    # the host (only 7777 is), so a direct-port redirect is a dead end for
    # every client except a same-host browser that happens to expose the port.
    running = {r["name"]: r for r in running_apps()}
    run_state = running.get(app_name)
    if run_state:
        qs = f"?{request.url.query}" if request.url.query else ""
        headers = None
        scheme = "https" if _request_is_https(request) else request.url.scheme
        if channel == "tailnet":
            # Opened from an opted-in name: the app answers on that name at its own port.
            hostname = _split_host(request.headers.get("host") or "")[0]
            target = f"{scheme}://{hostname}:{tailnet_port}{sub_path}{qs}"
        elif channel == "cloudflare":
            # Tunnel access → app subdomain on the tunnel domain. An app that isn't
            # shared there is the owner's only: the Lodge hands the owner a short
            # ticket the app's host trades for its cookie.
            td = tunnel_mgr.get_tunnel_domain()
            if not td:
                return refused(f"This Lodge has no address of its own for {app_name} on Cloudflare. "
                               f"Share {app_name} in Lodge → Apps to get a link.")
            params = [(k, v) for k, v in parse_qsl(request.url.query, keep_blank_values=True)
                      if k != _APP_OPEN_PARAM]
            if not is_state_sharing(run_state, app_obj):
                # A pass only for a step the owner took in the Lodge or the address bar. Any other page,
                # Cloudflare's sign-in included, gets a card to click: app root only, its path is dropped.
                if (request.headers.get("sec-fetch-site", "none").lower() not in {"same-origin", "none"}
                        or request.headers.get("sec-fetch-mode", "navigate").lower() != "navigate"):
                    return _app_gate_page(
                        f"Open {app_name}", f"You're signed in to your Lodge. Tap below to open {app_name}.",
                        f"/app/{app_name}/", f"Open {app_name}", status=200)
                params.append((_APP_OPEN_PARAM, _mint_app_token("open", app_name, _APP_OPEN_TTL)))
            query = urlencode(params)
            target = f"{scheme}://{app_name}.{td}{sub_path}" + (f"?{query}" if query else "")
            headers = {"Cache-Control": "no-store"}
        else:
            # Local access (localhost, 127.0.0.1, or the desktop shell) → app
            # subdomain on .localhost, preserving the lodge's port. *.localhost
            # resolves to loopback, so WebKit/Chromium reach it without DNS.
            port_part = f":{request.url.port}" if request.url.port else ""
            target = f"{request.url.scheme}://{app_name}.localhost{port_part}{sub_path}{qs}"
        return RedirectResponse(target, status_code=302, headers=headers)

    # Static fallback: serve from dist/ when not running
    rel_candidates = [path, f"{path}/index.html"] if path else ["index.html"]
    dist_dir = adir / "dist"
    if dist_dir.exists():
        for rel in rel_candidates:
            resolved = _contained_path(dist_dir, rel, allow_dotfiles=False)
            if resolved is None:
                return PlainTextResponse("Not found in app", status_code=404)
            if resolved.is_file():
                ext = resolved.suffix
                mime = MIME_TYPES.get(ext) or APP_MIME_TYPES.get(ext, "application/octet-stream")
                return Response(resolved.read_bytes(), media_type=mime, headers={"Cache-Control": "no-cache"})
        return PlainTextResponse("Not found in app", status_code=404)

    # Static fallback: serve files directly from app root (simple HTML apps)
    for rel in rel_candidates:
        resolved = _contained_path(adir, rel, allow_dotfiles=False)
        if resolved is None:
            return PlainTextResponse("Not found in app", status_code=404)
        if resolved.is_file():
            ext = resolved.suffix
            mime = MIME_TYPES.get(ext) or APP_MIME_TYPES.get(ext, "application/octet-stream")
            return Response(resolved.read_bytes(), media_type=mime, headers={"Cache-Control": "no-cache"})

    # Off-state placeholder — app exists but has no servable content
    return HTMLResponse(_app_placeholder(app_name, app_obj))


# --- WebSocket: live reload ---

@app.websocket("/livereload")
async def livereload_ws(ws: WebSocket):
    if not _lodge_websocket_request_allowed(ws):
        await ws.close(code=1008)
        return
    await ws.accept()
    _livereload_clients.add(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        _livereload_clients.discard(ws)


# --- WebSocket: browser terminal ---

@app.websocket("/tui")
async def tui_proxy(ws: WebSocket):
    """Attach the browser terminal directly to the requested tmux session."""
    if not _lodge_websocket_request_allowed(ws):
        await ws.close(code=1008)
        return
    session = ws.query_params.get("session", "main")
    if session == "main":
        tmux_name = "main"
    else:
        safe = "".join(c for c in session if c.isalnum() or c in "-_")
        if not safe or safe != session:
            await ws.close(code=1008)
            return
        from session_runtime import RuntimeHandle
        from sessions import SessionRegistry
        record = await asyncio.to_thread(
            SessionRegistry(WOLTS_DIR).get, safe, check_alive=False,
        )
        if record is None:
            await ws.close(code=1008)
            return
        tmux_name = RuntimeHandle.from_record(record).tmux_session_name or safe
    await ws.accept()
    try:
        attachment = await attach_tmux(tmux_name, WOLTS_DIR)
    except PtyBridgeError as error:
        try:
            await ws.send_text(f"\r\n[tui] connection failed: {error}\r\n")
            await ws.close()
        except Exception:
            pass
        return

    async def client_to_pty():
        while True:
            data = await ws.receive_text()
            if data.startswith("{"):
                try:
                    message = json.loads(data)
                    if message.get("type") == "resize":
                        attachment.resize(int(message["cols"]), int(message["rows"]))
                        continue
                except (ValueError, TypeError, KeyError, json.JSONDecodeError):
                    pass
            await attachment.write(data)

    async def pty_to_client():
        decoder = PtyTextDecoder()
        while True:
            data = await attachment.read()
            if not data:
                tail = decoder.feed(b"", final=True)
                if tail:
                    await ws.send_text(tail)
                return
            text = decoder.feed(data)
            if text:
                await ws.send_text(text)

    tasks = {
        asyncio.create_task(client_to_pty()),
        asyncio.create_task(pty_to_client()),
    }
    try:
        _done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    except WebSocketDisconnect:
        pass
    finally:
        for task in tasks:
            task.cancel()
        await attachment.close()


@app.websocket("/__woltspace_app_ws__/{path:path}")
async def subdomain_ws_proxy(ws: WebSocket, path: str):
    """Proxy WebSocket connections for subdomain apps (e.g. Vite HMR).

    blog.localhost:7777/any/path → ws://localhost:{port}/any/path
    corework.woltspace.com/any/path → ws://localhost:{port}/any/path
    """
    import asyncio
    import websockets

    if not _websocket_request_allowed(ws):
        await ws.close(code=1008)
        return

    host = ws.headers.get("host") or ""
    app_name = _extract_app_subdomain(host)
    if not app_name:
        await ws.close(code=1008)
        return
    target = await _proxied_app_target(app_name)
    port = target.port
    through_cloudflare = _request_channel(host, ws.headers) == "cloudflare"
    verified = None
    if _is_tailnet_app_host(host) and (
        _came_through_cloudflare(ws) or (ws.headers.get("origin") and not _same_app_origin(ws, host))
    ):
        await ws.close(code=1008)
        return
    if through_cloudflare and not target.public_shared:
        if not _same_app_origin(ws, host):
            await ws.close(code=1008)
            return
        if not _has_valid_app_open_cookie(ws, app_name):
            verified = await _verified_app_caller(ws, target.guests)
            if verified is None:
                _log_app_refused(ws, host, target)
                await ws.close(code=1008)
                return
    if port is None or (through_cloudflare and not target.cloudflare_on):
        await ws.close(code=1008)
        return

    # Preserve subprotocols (Vite uses "vite-ping" for keep-alive checks)
    subprotocols = ws.headers.get("sec-websocket-protocol", "").split(", ")
    subprotocols = [s for s in subprotocols if s]
    qs = f"?{ws.query_params}" if ws.query_params else ""
    upstream_url = f"ws://localhost:{port}/{path}{qs}"

    await ws.accept(subprotocol=subprotocols[0] if subprotocols else None)
    try:
        async with websockets.connect(
            upstream_url,
            subprotocols=subprotocols or None,
            additional_headers={"host": f"localhost:{port}",
                                **({"x-woltspace-verified-email": verified} if verified else {})},
        ) as upstream:
            async def client_to_upstream():
                try:
                    while True:
                        data = await ws.receive_text()
                        await upstream.send(data)
                except WebSocketDisconnect:
                    pass

            async def upstream_to_client():
                try:
                    async for msg in upstream:
                        await ws.send_text(msg)
                except Exception:
                    pass

            await asyncio.gather(client_to_upstream(), upstream_to_client())
    except Exception:
        try:
            await ws.close()
        except Exception:
            pass


# --- Pages (HTML) ---

@app.get("/tui")
async def tui_page(request: Request):
    # Rendering is read-only. The page wakes a resting session through the
    # existing same-origin-guarded POST /sessions/{name}/resume route.
    return templates.TemplateResponse(request, "tui.html", context={
        "cache_bust": int(time.time()),
    })


@app.get("/terminal")
async def terminal_page(request: Request):
    return templates.TemplateResponse(request, "terminal.html", context={
        "cache_bust": int(time.time()),
    })


@app.get("/settings")
async def settings_page(request: Request):
    """Shared configuration surface for the lodge and desktop shell."""
    harnesses = harness_metadata()
    return templates.TemplateResponse(request, "settings.html", context={
        "active_nav": "settings",
        "cache_bust": int(time.time()),
        "harness_default": get_default_harness(),
        "harnesses": harnesses,
        "harness_labels": {harness["id"]: harness["label"] for harness in harnesses},
        "idle_timeout": get_idle_timeout(),
        "flags": await run_in_threadpool(_flags_report_or_none),
    })


def _flags_report_or_none() -> dict | None:
    """The Settings page shows everything else even when the flag report fails."""
    try:
        return _flags_report()
    except Exception:  # the panel says so; the page stays up
        import logging

        logging.getLogger(__name__).exception("flag report failed")
        return None


# Flags read once at start are reported as the server saw them then. Only those keys
# are kept (an absent key stays absent): never the rest of the environment.
import flag_registry as _flag_registry  # noqa: E402 - container/lib, on the path above

_BOOT_FLAG_KEYS = _flag_registry.boot_keys()


def _boot_flag_env(environ) -> dict[str, str]:
    return {key: environ[key] for key in _BOOT_FLAG_KEYS if key in environ}


def _boot_platform() -> dict:
    """config.json's channel switches as the supervisor planned them, at start: only
    each channel's enabled value (load_platform), never the file's tokens."""
    try:
        from woltspace.config import config_path
        from woltspace.layout import RuntimeLayout

        return _flag_registry.load_platform(config_path(RuntimeLayout.from_env()))
    except Exception:  # noqa: BLE001 - the rows then read as unset, like an absent file
        return {}


_ENV_AT_BOOT = _boot_flag_env(os.environ)
_PLATFORM_AT_BOOT = _boot_platform()


def _flags_report() -> dict:
    """This server's own view of the lodge flags: its environment (read at boot or per
    use, as each row says) and woltspace.json now. Settings and `woltspace flags` share it.
    Every scope, per-wolt and build rows as their fixed catalog line: the route sits
    behind the same host guard as the Settings page."""
    import flag_registry

    environ = flag_registry.sampled(_ENV_AT_BOOT, os.environ)
    return flag_registry.build_report(
        flag_registry.load_config(WOLTS_DIR), environ,
        environment="server environment", observed=flag_registry.LIVE, platform=_PLATFORM_AT_BOOT)


@app.get("/api/flags")
async def flags_report():
    """Read-only: there is no route that changes a flag."""
    return JSONResponse(await run_in_threadpool(_flags_report), headers={"Cache-Control": "no-store"})


@app.get("/w/{wolt_name}")
async def lodge_wolt_page(request: Request, wolt_name: str):
    """The lodge-native page for one persistent collaborator."""
    wolt_dir = _builtin_wolt_dir(wolt_name)
    if wolt_dir is None:
        return PlainTextResponse("Not found", status_code=404)
    config = next((w for w in _configured_wolts() if w.get("dir") == wolt_name), {})
    return templates.TemplateResponse(request, "wolt.html", context={
        "active_nav": "",
        "cache_bust": int(time.time()),
        "wolt_name": wolt_name,
        "wolt": config,
    })


@app.get("/connectors")
async def connectors_page(request: Request):
    """Show lodge address and messaging connector health."""
    return templates.TemplateResponse(request, "connectors.html", context={
        "active_nav": "connectors",
        "cache_bust": int(time.time()),
    })


_CONNECTOR_NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


@app.post("/connectors/{name}/restart")
async def connector_restart(name: str):
    """Restart one connector: its code and config on disk run now, the lodge stays up."""
    from woltspace.channel_supervisor import active_supervisor

    if not _CONNECTOR_NAME_RE.fullmatch(name):
        return JSONResponse({"error": "invalid connector name"}, status_code=400)
    supervisor = active_supervisor()
    if supervisor is None:
        return JSONResponse(
            {"error": "this server does not run the connectors; restart the lodge instead"},
            status_code=409,
        )
    try:
        record = await asyncio.to_thread(supervisor.restart, name)
    except KeyError:
        return JSONResponse({"error": f"no connector named {name}"}, status_code=404)
    except (ValueError, RuntimeError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    print(f"[connectors] restarted {name} on request")
    return {"ok": True, "connector": record}


def _teams_available(request: Request) -> bool:
    import team_roster

    return (TOKEN_HEADER not in request.headers
            and team_roster.discovery_enabled(WOLTS_DIR)
            and tunnel_mgr.get_tunnel_mode() in {"off", "named"})


@app.get("/api/teams/directory")
async def teams_directory(request: Request):
    """Serve the read-only roster through the Lodge HTTP boundary."""
    import team_roster

    headers = {"Cache-Control": "no-store"}
    try:
        if _teams_available(request):
            if not await _teams_owner(request):
                return JSONResponse({"error": "forbidden"}, status_code=403, headers=headers)
            teams = await run_in_threadpool(team_roster.directory, WOLTS_DIR)
            return JSONResponse({"teams": teams}, headers=headers)
    except (OSError, sqlite3.Error):
        return JSONResponse({"error": "directory_unavailable"}, status_code=503, headers=headers)
    return JSONResponse({"error": "unsupported"}, status_code=404, headers=headers)


@app.post("/api/teams/message")
async def teams_message(request: Request):
    headers = {"Cache-Control": "no-store"}
    try:
        if not _teams_available(request) or not inbox.enabled(WOLTS_DIR):
            return JSONResponse({"error": "unsupported"}, status_code=404, headers=headers)
        if not await _teams_owner(request):
            return JSONResponse({"error": "forbidden"}, status_code=403, headers=headers)
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return JSONResponse({"error": "json_required"}, status_code=422, headers=headers)
        payload = await request.json()
        result = await run_in_threadpool(team_message.send, WOLTS_DIR, payload)
    except ValueError:
        return JSONResponse({"error": "invalid"}, status_code=422, headers=headers)
    except team_message.TooMany as exc:
        return JSONResponse({"error": "send_refused", "reason": exc.code, "members": exc.members,
                             "limit": team_message.WAKE_MAX}, status_code=409, headers=headers)
    except team_message.NoneQueued as exc:
        return JSONResponse({"error": "send_refused", "reason": exc.code, "queued": 0,
                             "members": exc.results}, status_code=409, headers=headers)
    except inbox.Refused as exc:
        status = 404 if exc.code == "team_missing" else 409
        return JSONResponse({"error": "send_refused"}, status_code=status, headers=headers)
    except inbox.Conflict:
        return JSONResponse({"error": "conflict"}, status_code=409, headers=headers)
    except (inbox.Unavailable, OSError, sqlite3.Error):
        return JSONResponse({"error": "send_unavailable"}, status_code=503, headers=headers)
    return JSONResponse(result, headers=headers)


async def _teams_owner(request: Request) -> bool:
    """With an owner address set (WOLTSPACE_TEAMS_OWNER_HOST), only its verified owner; a value
    that cannot serve as one still refuses. With none set, team settings and rooms have the
    reach of the rest of the Lodge page: the request already passed the host and origin guard,
    like the routes that start sessions."""
    if not os.getenv("WOLTSPACE_TEAMS_OWNER_HOST", "").strip():
        return True
    owner_host = _teams_owner_hostname()
    return await run_in_threadpool(
        teams_owner.allowed, request.headers, tunnel_mgr.get_tunnel_mode(),
        owner_host=owner_host, write=request.method not in _READ_ONLY_HTTP_METHODS,
    )


@app.api_route("/api/teams/room", methods=["GET", "POST"])
async def teams_room(request: Request):
    headers = {"Cache-Control": "no-store"}
    try:
        if not _teams_available(request) or not inbox.enabled(WOLTS_DIR):
            return JSONResponse({"error": "unsupported"}, status_code=404, headers=headers)
        if not await _teams_owner(request):
            return JSONResponse({"error": "forbidden"}, status_code=403, headers=headers)
        if request.method == "GET":
            team_id = int(request.query_params.get("team_id", ""))
            result = await run_in_threadpool(team_room.read, WOLTS_DIR, team_id)
        else:
            if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
                return JSONResponse({"error": "json_required"}, status_code=422, headers=headers)
            payload = await request.json()
            post, _created = await run_in_threadpool(team_room.send, WOLTS_DIR, payload)
            result = {"post": post}
    except ValueError:
        return JSONResponse({"error": "invalid"}, status_code=422, headers=headers)
    except inbox.Refused as exc:
        status = 404 if exc.code in ("team_missing", "parent_missing") else 409
        extra = {"reason": exc.code, "limit": inbox.TEAM_WAKE_MAX} if exc.code == "too_many_members" else {}
        return JSONResponse({"error": "room_refused", **extra}, status_code=status, headers=headers)
    except inbox.Conflict:
        return JSONResponse({"error": "conflict"}, status_code=409, headers=headers)
    except (inbox.Unavailable, OSError, sqlite3.Error):
        return JSONResponse({"error": "room_unavailable"}, status_code=503, headers=headers)
    return JSONResponse(result, headers=headers)


async def _teams_settings(request: Request, work):
    """Owner-only roster settings: the directory gate, then the verified owner, else no-store 403."""
    import team_roster

    headers = {"Cache-Control": "no-store"}
    try:
        if not _teams_available(request):
            return JSONResponse({"error": "unsupported"}, status_code=404, headers=headers)
        if not await _teams_owner(request):
            return JSONResponse({"error": "forbidden"}, status_code=403, headers=headers)
        return JSONResponse(await work(), headers=headers)
    except team_roster.TeamMissing:
        return JSONResponse({"error": "team_missing"}, status_code=404, headers=headers)
    except team_roster.RosterRefused as exc:
        return JSONResponse({"error": "refused", "reason": str(exc)}, status_code=409, headers=headers)
    except ValueError:
        return JSONResponse({"error": "invalid"}, status_code=422, headers=headers)
    except (OSError, sqlite3.Error):
        return JSONResponse({"error": "settings_unavailable"}, status_code=503, headers=headers)


@app.get("/api/teams/settings")
async def teams_settings_get(request: Request, team_id: str | None = None):
    return await _teams_settings(request, lambda: run_in_threadpool(team_settings.read, WOLTS_DIR, team_id))


@app.post("/api/teams/settings")
async def teams_settings_post(request: Request):
    async def work():
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise ValueError("json required")
        return await run_in_threadpool(team_settings.save, WOLTS_DIR, await request.json())
    return await _teams_settings(request, work)


@app.get("/teams")
async def teams_page(request: Request):
    """Point to session-scoped team discovery without reading a roster."""
    return templates.TemplateResponse(request, "teams.html", context={
        "active_nav": "teams",
        "cache_bust": int(time.time()),
    })


@app.get("/inbox")
async def inbox_page(request: Request):
    """Each agent's mailbox by counts, read from /inbox/summary; never message text."""
    return templates.TemplateResponse(request, "inbox.html", context={
        "active_nav": "inbox",
        "cache_bust": int(time.time()),
    })


@app.get("/wolves")
async def wolves_page(request: Request):
    """The wolves: every scheduled wake-up in the lodge, editable in place.

    The page renders the wolt picker from disk and reads everything else from
    the /wolf/crons API, the same one `woltspace wolf` drives.
    """
    wolts = [
        {"name": wolt["dir"], "type": wolt.get("type", "rodent"), "emoji": wolt["emoji"]}
        for wolt in _configured_wolts()
    ]
    return templates.TemplateResponse(request, "wolves.html", context={
        "active_nav": "wolves",
        "cache_bust": int(time.time()),
        "wolts": wolts,
    })


# --- Hub: share wolts the way model hubs share models ---

_HUB_CATALOG = Path(__file__).with_name("hub_catalog.json")
_HUB_EMOJI = {"fox": "🦊", "owl": "🦉", "badger": "🦡"}


def _hub_catalog() -> dict:
    """The hub's shelf: crafts and listed wolts. Read per request so edits show up live."""
    try:
        data = json.loads(_HUB_CATALOG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"crafts": [], "wolts": []}
    listed = {w.get("source") for w in data.get("wolts", [])}
    local = {w["dir"]: w for w in _configured_wolts()}
    for name, rec in _hub_read("published.json").items():
        if rec.get("source") in listed or name not in local or rec.get("audience", "everyone") != "everyone":
            continue
        lw = local[name]
        learnings = WOLTS_DIR / name / "wolt" / "memory" / "learnings.md"
        count = sum(1 for line in learnings.read_text(encoding="utf-8").splitlines()
                    if line.startswith("- ")) if learnings.is_file() else 0
        data.setdefault("wolts", []).insert(0, {
            "owner": rec.get("owner", "you"), "name": name, "type": lw.get("type", "rodent"),
            "craft": lw.get("craft", ""), "tagline": lw.get("description") or lw.get("role") or "",
            "learnings": count, "local": name, "source": rec.get("source"), "featured": True,
        })
    published_names = {w["local"] for w in data.get("wolts", []) if w.get("local") and w.get("source")}
    data["wolts"] = [w for w in data.get("wolts", [])
                     if not (w.get("example") and w.get("local") in published_names)]
    for w in data.get("wolts", []):
        w["emoji"] = _HUB_EMOJI.get(w.get("type", ""), creature_emoji(w.get("type") or "rodent"))
        if w.get("source") and not w.get("example"):
            w["href"] = f"/hub/@{w['owner']}/{w['name']}"
        else:
            w["href"] = f"/hub/{w['local']}" if w.get("local") else "#"
    return data


def _hub_ago(ts: float) -> str:
    """'3 days ago', the way a hub listing reads."""
    secs = max(0, time.time() - ts)
    for unit, n in (("year", 31536000), ("month", 2592000), ("day", 86400), ("hour", 3600), ("minute", 60)):
        if secs >= n:
            k = int(secs // n)
            return f"{k} {unit}{'s' if k != 1 else ''} ago"
    return "just now"


def _hub_markdown(text: str) -> str:
    """Render a wolt card. Raw HTML in the source is escaped, not passed through."""
    try:
        from markdown_it import MarkdownIt
    except ImportError:  # rich normally brings it; fall back to plain text
        from html import escape
        return f"<pre>{escape(text)}</pre>"
    return MarkdownIt("commonmark", {"html": False}).enable("table").render(text)


def _hub_wolt_card(wolt: dict) -> dict:
    """What sharing this wolt as a seed would carry, read from disk."""
    from woltspace.seed import SeedError, _authored_rules

    home = Path(wolt["home"])
    memory = home / "wolt" / "memory"

    def size(path: Path) -> int:
        return path.stat().st_size if path.is_file() else 0

    def mtime(path: Path) -> float:
        return path.stat().st_mtime if path.exists() else 0.0

    identity_path = memory / "identity.md"
    identity = identity_path.read_text(encoding="utf-8") if identity_path.is_file() else ""
    learnings_path = memory / "learnings.md"
    learnings = [
        line[2:].strip()
        for line in (learnings_path.read_text(encoding="utf-8").splitlines() if learnings_path.is_file() else [])
        if line.startswith("- ")
    ]
    try:
        rules = _authored_rules(home / "CLAUDE.md")
    except SeedError:
        rules = ""
    skills_dir = home / ".claude" / "skills"
    skills = sorted(
        p.name for p in skills_dir.iterdir()
        if p.is_dir() and not p.name.startswith("woltspace")
    ) if skills_dir.is_dir() else []

    def row(name, note, path=None, travels="yes", nbytes=None):
        stamp = mtime(path) if path else 0.0
        return {
            "name": name, "note": note, "travels": travels,
            "bytes": size(path) if nbytes is None and path else (nbytes or 0),
            "updated": _hub_ago(stamp) if stamp else "",
            "viewable": name in _HUB_FILES,
        }

    files = [
        row("wolt.json", "name, creature, role", home / "wolt" / "wolt.json"),
        row("identity.md", "the wolt card: who it is, its voice", identity_path),
        row("CLAUDE.md", "authored rules only", home / "CLAUDE.md", nbytes=len(rules.encode())),
        *(row(f"skills/{s}/", "user skill", skills_dir / s) for s in skills),
        row("learnings.md", f"{len(learnings)} lessons it learned from you", learnings_path, travels="proposed"),
        row("context.md", "what it's working on right now", memory / "context.md", travels="no"),
        row("site/ · sparks/ · .env", "artifacts and secrets", travels="no"),
    ]
    updated = max([mtime(identity_path), mtime(learnings_path), mtime(home / "wolt" / "wolt.json")])
    provenance = wolt.get("provenance") or {}
    return {
        **wolt,
        "identity": identity,
        "card_html": _hub_markdown(identity) if identity else "",
        "learnings": learnings,
        "skills": skills,
        "files": files,
        "updated": _hub_ago(updated) if updated else "",
        "source": provenance.get("url") or provenance.get("source") or "",
        "source_handle": _hub_handle(provenance.get("url") or provenance.get("source") or ""),
    }


@app.get("/hub")
async def hub_page(request: Request, craft: str = ""):
    """The hub: trending wolts, shelves by craft, and the wolts you could share."""
    catalog = _hub_catalog()
    crafts = catalog["crafts"]
    wolts = catalog["wolts"]
    for c in crafts:
        members = [w for w in wolts if w.get("craft") == c["id"]]
        c["count"] = len(members)
        c["types"] = [w.get("type", "rodent") for w in members][:6]
    current = next((c for c in crafts if c["id"] == craft), None)
    shelf = [w for w in wolts if current and w.get("craft") == current["id"]]
    trending = sorted(wolts, key=lambda w: (not w.get("featured"), -w.get("learnings", 0)))[:3]
    yours = [{"dir": w["dir"], "emoji": w["emoji"], "type": w.get("base_type") or w.get("type", "rodent")}
             for w in _configured_wolts()]
    return templates.TemplateResponse(request, "hub.html", context={
        "active_nav": "hub",
        "cache_bust": int(time.time()),
        "crafts": [c for c in crafts if c["count"]],
        "craft": current,
        "shelf": shelf,
        "trending": trending,
        "wolts": wolts,
        "yours": yours,
        "installed": {w["dir"] for w in yours},
    })


def _hub_state() -> Path:
    path = WOLTS_DIR / ".space" / "hub"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _hub_read(name: str) -> dict:
    try:
        return json.loads((_hub_state() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _hub_pack(wolt_name: str, output: Path):
    """A seed of one wolt, learnings included: sharing a wolt means sharing what it learned."""
    from woltspace.seed import create_seed
    has_learnings = (WOLTS_DIR / wolt_name / "wolt" / "memory" / "learnings.md").is_file()
    return create_seed(
        wolts_dir=WOLTS_DIR, output=output, name=wolt_name, wolt_names=[wolt_name],
        learnings=[wolt_name] if has_learnings else [],
    )


def _hub_install(source: str | Path, label: str = "") -> dict:
    """Install a seed; `label` replaces a throwaway local path in provenance.

    GitHub sources are cloned with the lodge's GitHub sign-in, so a private wolt
    you were invited to (or one owned by your organization) installs the same way.
    """
    import tempfile
    from woltspace.seed import SeedError, install_seed

    def install(src) -> dict:
        try:
            return install_seed(source=src, wolts_dir=WOLTS_DIR, install_root=WOLTSPACE_DIR)
        except SeedError as exc:
            taken = re.search(r"overwrite existing names: (.+)", str(exc))
            if taken:
                raise SeedError(f"You already have a wolt named {taken.group(1)}.") from exc
            archived = re.search(r"an archived wolt is named (\S+?):", str(exc))
            if archived:
                raise SeedError(f"{archived.group(1)} is in your archive. Restore or delete it in Settings, then try again.") from exc
            raise

    text = str(source)
    if text.startswith("https://github.com/"):
        with tempfile.TemporaryDirectory(prefix="woltspace-hub-get-") as tmp:
            checkout = Path(tmp) / "wolt"
            cloned = subprocess.run(["git", *_GH_GIT, "clone", "--depth", "1", "-q", "--", text, str(checkout)],
                                    capture_output=True, text=True, timeout=120)
            if cloned.returncode:
                raise SeedError("Couldn't get that wolt. It may have been unpublished, or it's private and not shared with you.")
            revision = subprocess.run(["git", "-C", str(checkout), "rev-parse", "HEAD"],
                                      capture_output=True, text=True).stdout.strip()
            result = install(checkout)
        provenance = {"source": text, "url": text, "format": "woltspace.colony-seed/v1"}
        if revision:
            provenance["revision"] = revision
        label = ""
    else:
        result = install(source)
        provenance = None
    for name in result.get("wolts", []) if (label or provenance) else []:
        path = WOLTS_DIR / name / "wolt" / "wolt.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        if provenance:
            config["provenance"] = provenance
        else:
            config.setdefault("provenance", {})["source"] = label
        write_json_atomic(path, config)
    if provenance:
        result["source"] = provenance
    return result


def _hub_github_login() -> str:
    """The GitHub account the lodge's `gh` is signed in as, or ''."""
    try:
        result = subprocess.run(
            ["gh", "api", "user", "--jq", ".login"], capture_output=True, text=True, timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _hub_err(exc: Exception, status: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "error": str(exc)}, status_code=status)


@app.post("/hub/install-link")
async def hub_install_link(payload: dict = Body(...)):
    """Install a wolt from its hub name (owner/name) or a link to it."""
    from woltspace.seed import SeedError
    source = _hub_source_for(str(payload.get("url") or ""))
    if not source:
        return _hub_err(SeedError("Paste a wolt's hub name, like jerpint/onboardie."))
    try:
        result = await asyncio.to_thread(_hub_install, source)
    except SeedError as exc:
        return _hub_err(exc)
    return {"ok": True, **result}


@app.post("/hub/install")
async def hub_install(payload: dict = Body(...)):
    """Install a listed wolt from its public seed repository."""
    from woltspace.seed import SeedError
    source = str(payload.get("source") or "")
    listed = {w.get("source") for w in _hub_catalog()["wolts"] if w.get("source")}
    if source not in listed:
        return _hub_err(SeedError("That wolt isn't on the hub."))
    try:
        result = await asyncio.to_thread(_hub_install, source)
    except SeedError as exc:
        return _hub_err(exc)
    return {"ok": True, **result}


# Files a hub page can show. Only the card and the learnings are editable here;
# everything else is read-only, and nothing outside this list is reachable.
_HUB_FILES = {
    "wolt.json": ("wolt/wolt.json", False),
    "identity.md": ("wolt/memory/identity.md", True),
    "CLAUDE.md": ("CLAUDE.md", False),
    "learnings.md": ("wolt/memory/learnings.md", True),
    "context.md": ("wolt/memory/context.md", False),
}


def _hub_file_path(wolt_name: str, file_name: str) -> tuple[Path, bool] | None:
    if file_name not in _HUB_FILES or not any(w.get("dir") == wolt_name for w in _configured_wolts()):
        return None
    rel, editable = _HUB_FILES[file_name]
    return WOLTS_DIR / wolt_name / rel, editable


@app.get("/hub/{wolt_name}/files/{file_name}")
async def hub_file_read(wolt_name: str, file_name: str):
    """Show one of a wolt's files inline on its hub page."""
    found = _hub_file_path(wolt_name, file_name)
    if found is None:
        return JSONResponse({"ok": False, "error": "not found"}, status_code=404)
    path, editable = found
    content = path.read_text(encoding="utf-8") if path.is_file() else ""
    if file_name == "CLAUDE.md":
        from woltspace.seed import SeedError, _authored_rules
        try:
            content = _authored_rules(path)
        except SeedError:
            pass
    return {"ok": True, "name": file_name, "content": content, "editable": editable}


@app.put("/hub/{wolt_name}/files/{file_name}")
async def hub_file_write(wolt_name: str, file_name: str, payload: dict = Body(...)):
    """Save a human edit to a wolt's card or learnings."""
    found = _hub_file_path(wolt_name, file_name)
    if found is None or not found[1]:
        return JSONResponse({"ok": False, "error": "This file can't be edited here."}, status_code=403)
    content = payload.get("content")
    if not isinstance(content, str) or len(content.encode()) > 1024 * 1024:
        return JSONResponse({"ok": False, "error": "Send the file's text (under 1 MB)."}, status_code=400)
    path = found[0]
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text_atomic(path, content if content.endswith("\n") else content + "\n")
    return {"ok": True}


@app.get("/hub/{wolt_name}/publish")
async def hub_publish_preview(wolt_name: str):
    """Everything that would go public, for the human to read before publishing."""
    import tempfile
    from woltspace.seed import SeedError
    if not any(w.get("dir") == wolt_name for w in _configured_wolts()):
        return PlainTextResponse("Not found", status_code=404)

    def preview() -> dict:
        with tempfile.TemporaryDirectory(prefix="woltspace-hub-") as tmp:
            out = Path(tmp) / "seed"
            try:
                _hub_pack(wolt_name, out)
            except SeedError as exc:
                return {"ok": False, "error": str(exc)}
            base = out / "wolts" / wolt_name
            read = lambda n: (base / n).read_text(encoding="utf-8") if (base / n).is_file() else ""
            return {"ok": True, "identity": read("identity.md"), "rules": read("rules.md"),
                    "learnings": read("learnings.md")}

    result = await asyncio.to_thread(preview)
    result["github"] = await asyncio.to_thread(_hub_github_login)
    result["published"] = _hub_read("published.json").get(wolt_name)
    return result


_GH_GIT = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")
_GH_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")


def _hub_learning_count(wolt_name: str) -> int:
    path = WOLTS_DIR / wolt_name / "wolt" / "memory" / "learnings.md"
    if not path.is_file():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("- "))


def _hub_changes(wolt_name: str, record: dict) -> dict | None:
    """What changed since this wolt was last published, or None if nothing did."""
    import tempfile
    from woltspace.seed import SeedError
    if not record.get("digest"):
        return None
    with tempfile.TemporaryDirectory(prefix="woltspace-hub-") as tmp:
        try:
            digest = _hub_pack(wolt_name, Path(tmp) / "seed").digest
        except SeedError:
            return None
    if digest == record["digest"]:
        return None
    return {"new_learnings": max(0, _hub_learning_count(wolt_name) - record.get("learnings", 0))}


@app.post("/hub/{wolt_name}/unpublish")
async def hub_unpublish(wolt_name: str):
    """Take a wolt off GitHub and the hub. Copies people already installed are theirs to keep."""
    from woltspace.seed import SeedError
    record = _hub_read("published.json").get(wolt_name)
    if not record:
        return _hub_err(SeedError(f"{wolt_name} isn't published."))
    repo = record["url"].removeprefix("https://github.com/")

    def unpublish() -> dict:
        deleted = subprocess.run(["gh", "repo", "delete", repo, "--yes"],
                                 capture_output=True, text=True, timeout=60)
        how = "deleted"
        if deleted.returncode:
            # Deleting needs an extra GitHub permission many sign-ins lack. Hiding
            # the repo still takes the wolt off the hub and stops new installs.
            hidden = subprocess.run(["gh", "repo", "edit", repo, "--visibility", "private",
                                     "--accept-visibility-change-consequences"],
                                    capture_output=True, text=True, timeout=60)
            if hidden.returncode:
                raise SeedError(f"Couldn't unpublish: {(deleted.stderr or hidden.stderr).strip()[:300]}")
            how = "hidden"
        published = _hub_read("published.json")
        published.pop(wolt_name, None)
        write_json_atomic(_hub_state() / "published.json", published)
        shutil.rmtree(_hub_state() / "published" / wolt_name, ignore_errors=True)
        return {"how": how, "url": record["url"], "handle": record.get("handle", "")}

    try:
        result = await asyncio.to_thread(unpublish)
    except (SeedError, subprocess.TimeoutExpired) as exc:
        return _hub_err(exc)
    return {"ok": True, **result}


@app.post("/hub/{wolt_name}/publish")
async def hub_publish(wolt_name: str, payload: dict = Body(default={})):
    """Put this wolt in its own GitHub repo, for everyone or for people you choose.

    GitHub does the access control: "everyone" is a public repo listed on the hub,
    "people" is a private repo with those people invited read-only.
    """
    from woltspace.seed import SeedError
    if not any(w.get("dir") == wolt_name for w in _configured_wolts()):
        return PlainTextResponse("Not found", status_code=404)
    audience = payload.get("audience", "everyone")
    people = [p.strip().lstrip("@") for p in payload.get("people", []) if isinstance(p, str) and p.strip()]

    def publish() -> dict:
        if audience not in {"everyone", "people"}:
            raise SeedError("Choose who can get it.")
        login = _hub_github_login()
        if not login:
            raise SeedError("Sign in once first: run `gh auth login` in a terminal.")
        if audience == "people":
            if not people:
                raise SeedError("Add at least one GitHub username.")
            bad = [p for p in people if not _GH_NAME.fullmatch(p)]
            if bad:
                raise SeedError(f"That doesn't look like a GitHub username: {bad[0]}")
        owner = login
        repo = f"{owner}/{wolt_name}-wolt"
        visibility = "public" if audience == "everyone" else "private"

        out = _hub_state() / "published" / wolt_name
        if out.exists():
            shutil.rmtree(out)
        summary = _hub_pack(wolt_name, out)

        def run(*cmd: str) -> subprocess.CompletedProcess:
            return subprocess.run(cmd, cwd=out, capture_output=True, text=True, timeout=120)

        def check(result: subprocess.CompletedProcess) -> None:
            if result.returncode:
                raise SeedError(f"Publishing failed: {(result.stderr or result.stdout).strip()[:300]}")

        run("git", "init", "-q", "-b", "main")
        run("git", "add", "-A")
        check(run("git", "-c", "user.name=woltspace hub", "-c", "user.email=hub@woltspace.invalid",
                  "commit", "-qm", f"Publish {wolt_name}"))
        if run("gh", "repo", "view", repo).returncode == 0:
            check(run("gh", "repo", "edit", repo, "--visibility", visibility,
                      "--accept-visibility-change-consequences"))
        else:
            check(run("gh", "repo", "create", repo, f"--{visibility}",
                      "--description", f"{wolt_name}, a wolt you can install with woltspace"))
        check(run("git", *_GH_GIT, "push", "-q", "--force", f"https://github.com/{repo}.git", "main"))
        for person in people if audience == "people" else []:
            check(run("gh", "api", "-X", "PUT", f"repos/{repo}/collaborators/{person}", "-f", "permission=pull"))

        record = {"owner": owner, "handle": f"{owner}/{wolt_name}", "audience": audience, "people": people if audience == "people" else [],
                  "source": f"https://github.com/{repo}.git", "url": f"https://github.com/{repo}",
                  "at": int(time.time()), "digest": summary.digest,
                  "learnings": _hub_learning_count(wolt_name)}
        published = _hub_read("published.json")
        published[wolt_name] = record
        write_json_atomic(_hub_state() / "published.json", published)
        return record

    try:
        record = await asyncio.to_thread(publish)
    except (SeedError, subprocess.TimeoutExpired) as exc:
        return _hub_err(exc)
    return {"ok": True, **record}


_HUB_REMOTE_TTL = 600  # seconds a fetched listing stays fresh


def _hub_handle(source: str) -> str:
    """The short hub name for a wolt's storage URL: 'owner/name', like owner/model."""
    for w in _hub_catalog()["wolts"]:
        if w.get("source") == source:
            return f"{w['owner']}/{w['name']}"
    m = re.match(r"https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", source or "")
    if not m:
        return ""
    name = m.group(2)[:-5] if m.group(2).endswith("-wolt") else m.group(2)
    return f"{m.group(1)}/{name}"


def _hub_source_for(text: str) -> str:
    """Turn what someone pasted (a hub name, hub link, or storage link) into a storage URL."""
    text = text.strip().rstrip("/")
    m = re.search(r"/hub/@([\w.-]+)/([\w.-]+)$", text)
    if m:
        text = f"{m.group(1)}/{m.group(2)}"
    m = re.fullmatch(r"https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?", text)
    if m:
        return f"https://github.com/{m.group(1)}/{m.group(2)}.git"
    m = re.fullmatch(r"@?([\w.-]+)/([\w.-]+)", text)
    if not m:
        return ""
    for w in _hub_catalog()["wolts"]:
        if w.get("owner") == m.group(1) and w.get("name") == m.group(2) and w.get("source"):
            return w["source"]
    return f"https://github.com/{m.group(1)}/{m.group(2)}-wolt.git"


def _hub_remote_card(listing: dict) -> dict:
    """A listed wolt's page, read from its published seed (cached briefly)."""
    from woltspace.seed import SeedError, inspect_seed

    cache = _hub_state() / "cache" / f"{listing['owner']}--{listing['name']}"
    fresh = cache.is_dir() and time.time() - cache.stat().st_mtime < _HUB_REMOTE_TTL
    if not fresh:
        tmp = cache.with_name(cache.name + ".partial")
        shutil.rmtree(tmp, ignore_errors=True)
        cloned = subprocess.run(["git", *_GH_GIT, "clone", "--depth", "1", "-q", "--",
                                 listing["source"], str(tmp)], capture_output=True, text=True, timeout=120)
        if cloned.returncode:
            shutil.rmtree(tmp, ignore_errors=True)
            raise SeedError("Couldn't reach this wolt right now. Try again in a minute.")
        shutil.rmtree(cache, ignore_errors=True)
        tmp.rename(cache)
    summary = inspect_seed(cache)
    name = listing["name"] if listing["name"] in summary.wolts else summary.wolts[0]
    base = cache / "wolts" / name
    read = lambda n: (base / n).read_text(encoding="utf-8") if (base / n).is_file() else ""
    config = json.loads(read("wolt.json") or "{}")
    identity, rules, learnings_text = read("identity.md"), read("rules.md"), read("learnings.md")
    learnings = [l[2:].strip() for l in learnings_text.splitlines() if l.startswith("- ")]
    skills = sorted(p.name for p in (base / "skills").iterdir()) if (base / "skills").is_dir() else []
    when = subprocess.run(["git", "-C", str(cache), "log", "-1", "--format=%ct"],
                          capture_output=True, text=True).stdout.strip()
    kb = lambda n: (base / n).stat().st_size if (base / n).is_file() else 0
    files = [
        {"name": "wolt.json", "note": "name, creature, role", "bytes": kb("wolt.json"), "travels": "yes", "updated": "", "viewable": False},
        {"name": "identity.md", "note": "the wolt card: who it is, its voice", "bytes": kb("identity.md"), "travels": "yes", "updated": "", "viewable": False},
        {"name": "rules.md", "note": "its rules", "bytes": kb("rules.md"), "travels": "yes", "updated": "", "viewable": False},
        *({"name": f"skills/{s}/", "note": "skill", "bytes": 0, "travels": "yes", "updated": "", "viewable": False} for s in skills),
        *([{"name": "learnings.md", "note": f"{len(learnings)} lessons", "bytes": kb("learnings.md"), "travels": "yes", "updated": "", "viewable": False}] if learnings_text else []),
    ]
    wtype = config.get("type", listing.get("type", "rodent"))
    return {
        "dir": name, "type": wtype, "base_type": base_type(wtype), "emoji": listing.get("emoji") or creature_emoji(wtype),
        "role": config.get("role", ""), "description": config.get("description", listing.get("tagline", "")),
        "identity": identity, "card_html": _hub_markdown(identity) if identity else "",
        "rules": rules, "learnings": learnings, "skills": skills, "files": files,
        "updated": _hub_ago(float(when)) if when.isdigit() else "",
        "source": listing["source"], "owner": listing["owner"],
    }


@app.get("/hub/@{owner}/{name}")
async def hub_listed_page(request: Request, owner: str, name: str, tab: str = "card"):
    """A listed wolt's own page, the way a model hub gives every model a page."""
    from woltspace.seed import SeedError
    listing = next((w for w in _hub_catalog()["wolts"]
                    if w.get("owner") == owner and w.get("name") == name and w.get("source")), None)
    if listing is None:
        return PlainTextResponse("Not found", status_code=404)
    try:
        card = await asyncio.to_thread(_hub_remote_card, listing)
    except (SeedError, subprocess.TimeoutExpired, OSError) as exc:
        return templates.TemplateResponse(request, "hub_wolt.html", context={
            "active_nav": "hub", "cache_bust": int(time.time()), "remote": True, "unreachable": str(exc),
            "w": {"dir": name, "type": listing.get("type", "rodent"), "base_type": listing.get("type", "rodent"),
                  "emoji": listing.get("emoji", ""), "role": "", "learnings": [], "skills": [], "files": [],
                  "card_html": "", "description": listing.get("tagline", ""), "source": listing["source"],
                  "owner": owner, "updated": ""},
            "listing": listing, "installed": False, "tab": "card", "published": None, "changes": None,
        })
    installed = any(w.get("dir") == card["dir"] for w in _configured_wolts())
    return templates.TemplateResponse(request, "hub_wolt.html", context={
        "active_nav": "hub", "cache_bust": int(time.time()), "remote": True,
        "w": card, "listing": listing, "installed": installed,
        "tab": tab if tab in {"card", "files", "learnings"} else "card",
        "published": None, "changes": None,
    })


@app.get("/hub/{wolt_name}")
async def hub_wolt_page(request: Request, wolt_name: str, tab: str = "card"):
    """One wolt's hub page: who it is, what it learned, and the buttons to share it."""
    wolt = next((w for w in _configured_wolts() if w.get("dir") == wolt_name), None)
    if wolt is None:
        return PlainTextResponse("Not found", status_code=404)
    published = _hub_read("published.json").get(wolt_name)
    changes = await asyncio.to_thread(_hub_changes, wolt_name, published) if published else None
    return templates.TemplateResponse(request, "hub_wolt.html", context={
        "active_nav": "hub",
        "cache_bust": int(time.time()),
        "w": _hub_wolt_card(wolt),
        "published": published,
        "changes": changes,
        "tab": tab if tab in {"card", "files", "learnings"} else "card",
    })


@app.get("/a/{app_name}")
async def app_page(app_name: str, request: Request):
    if not get_app(app_name):
        return PlainTextResponse("App not found", status_code=404)
    return templates.TemplateResponse(request, "app.html", context={
        "active_nav": "apps",
        "app_name": app_name,
        "cache_bust": int(time.time()),
    })


# jerpint: this one will be important to nail we might review onboarding flow
@app.get("/onboard")
async def onboard_page():
    """Compatibility route: first-run setup now lives in the lodge itself."""
    return RedirectResponse("/", status_code=307)


@app.get("/placeholder.html")
async def placeholder_page():
    """Idle viewport — shown when no session is active.

    Dedicated route so wolt site dirs can't shadow the platform file.
    """
    resp = await _serve_platform_file("placeholder.html")
    return resp or PlainTextResponse("placeholder.html not found", status_code=500)


# --- The Lodge page ---

@app.api_route("/api/{path:path}", methods=["GET", "POST"])
async def lodge_page_call(path: str, request: Request):
    """The Lodge page's own calls. The lodge's own /api routes are declared above and win,
    under every method: a method the lodge does not take there is refused, never passed on."""
    if any(getattr(route, "endpoint", None) is not lodge_page_call
           and getattr(route, "path", "").startswith("/api/")
           and route.path_regex.match(request.url.path)
           for route in app.router.routes):
        return JSONResponse({"detail": "Method Not Allowed"}, status_code=405)
    if not lodge_page.running():
        return JSONResponse({"error": "not found"}, status_code=404)
    return await lodge_page.forward(request)


def _classic_home(request: Request):
    return templates.TemplateResponse(request, "home.html", context={
        "active_nav": "home",
        "cache_bust": int(time.time()),
    })


@app.get("/classic")
async def classic_home(request: Request):
    """The home page from before the Lodge."""
    return _classic_home(request)


# --- Catch-all: static files ---

@app.get("/{path:path}")
async def catch_all(path: str, request: Request):
    # Root → the Lodge page. The earlier home answers at /classic, at its own
    # views (/?view=wolts), and at the root while the Lodge page is off.
    if path == "" or path == "/":
        if lodge_page.running() and "view" not in request.query_params:
            return await lodge_page.forward(request)
        return _classic_home(request)
    if lodge_page.serves(f"/{path}") and lodge_page.running():
        return await lodge_page.forward(request)

    # Try wolt site first, then platform public dir
    resp = await _serve_static(f"/{path}", request)
    if resp:
        return resp
    resp = await _serve_platform_file(path)
    if resp:
        return resp
    return PlainTextResponse("Not found", status_code=404)


_start_time = time.time()
