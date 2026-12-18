"""Lodge tunnel — starts cloudflared at server boot, writes URL + PID to state."""

import contextlib
import json
import logging
import os
import signal
import tempfile
import threading
import time
from pathlib import Path

from .config import SPACE_PLATFORM_DIR, WOLTS_DIR, WOLTSPACE_DIR

log = logging.getLogger("woltspace.tunnel")

TUNNEL_STATE_FILE = SPACE_PLATFORM_DIR / "tunnel.json"

_tunnel_url: str = ""
_log_dir: str | None = None  # private (0700), outside the data root, one per server
_tunnel_domain: str = ""   # e.g. "woltspace.com" — parent domain for app subdomains
_tunnel_hostname: str = ""  # e.g. "jerpint.woltspace.com" — the lodge itself

# Supervision: cloudflared can exit long after it started (a failed first
# connect, a network blip), so a watcher restarts it with back-off.
_POLL_S = 10.0
_BACKOFF_START_S = 5.0
_BACKOFF_CAP_S = 300.0
_STABLE_S = 300.0  # up this long -> back-off starts over
_REAP_S = 5.0  # SIGTERM grace before SIGKILL
_stop = threading.Event()
_lock = threading.Lock()  # one launch at a time; shutdown waits for it
_pid: int | None = None
_watcher: threading.Thread | None = None
_clock = time.monotonic
_retry_at: float | None = None  # monotonic time of the watcher's next try, in memory only
_stood_down = False  # the watcher quit because another instance took over

# Lazy import helper — container/lib is on sys.path at runtime
_lib_imported = False


def _import_lib():
    global _lib_imported
    if not _lib_imported:
        import sys
        sys.path.insert(0, str(WOLTSPACE_DIR / "container" / "lib"))
        _lib_imported = True


def get_tunnel_url() -> str:
    return _tunnel_url


def get_tunnel_domain() -> str:
    """Parent domain for wildcard app subdomains (e.g. 'woltspace.com')."""
    return _tunnel_domain


def get_tunnel_hostname() -> str:
    """Lodge hostname (e.g. 'jerpint.woltspace.com') — excluded from app routing."""
    return _tunnel_hostname


def get_tunnel_mode() -> str:
    """Return the public lifecycle kind without exposing tunnel state details."""
    if not _tunnel_url:
        return "off"
    mode = _read_state().get("type")
    return mode if mode in {"named", "quick"} else "quick"


def _parse_tunnel_domain(url: str):
    """Extract parent domain from tunnel URL for wildcard subdomain routing.

    "https://jerpint.woltspace.com" → hostname="jerpint.woltspace.com", domain="woltspace.com"
    """
    global _tunnel_domain, _tunnel_hostname
    if not url:
        return
    from urllib.parse import urlparse
    hostname = urlparse(url).hostname or ""
    _tunnel_hostname = hostname
    parts = hostname.split(".", 1)
    if len(parts) == 2:
        _tunnel_domain = parts[1]
        log.info(f"subdomain routing: *.{_tunnel_domain} (lodge: {_tunnel_hostname})")


def _read_state() -> dict:
    try:
        return json.loads(TUNNEL_STATE_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _write_state(state: dict):
    """Stamp every tunnel record with the instance that started it.

    Without the stamp nothing can tell "my own tunnel" from "somebody else's",
    which is how a stray control plane came to delete the incumbent's state on
    its way out.
    """
    stamped = dict(state)
    if stamped:
        stamped.setdefault("instance_id", os.environ.get("WOLTSPACE_INSTANCE_ID", ""))
    TUNNEL_STATE_FILE.write_text(json.dumps(stamped))


def start_tunnel():
    """Start the lodge tunnel and its watcher. Called once at server boot."""
    global _watcher
    _import_lib()
    from tunnel import stop_cloudflared

    if os.environ.get("WOLTSPACE_PUBLIC_TUNNEL", "false").lower() != "true":
        log.info("tunnel disabled")
        return

    SPACE_PLATFORM_DIR.mkdir(parents=True, exist_ok=True)

    # Kill any orphaned tunnel from a previous server run. `stop_cloudflared`
    # validates that the pid is still cloudflared before signalling, so a
    # recycled pid is simply discarded rather than shot: the state file names a
    # number, which is not evidence that the process it named still exists.
    old_state = _read_state()
    old_pid = old_state.get("pid")
    if old_pid:
        if stop_cloudflared(old_pid):
            log.info(f"stopped orphaned tunnel (pid {old_pid})")
        else:
            log.info(f"discarding stale tunnel state (pid {old_pid} is not cloudflared)")

    # Parse domain for wildcard subdomain routing
    _parse_tunnel_domain(os.environ.get("CLOUDFLARE_TUNNEL_URL") or "")

    _stop.clear()
    with _lock:
        up = _launch()
    _watcher = threading.Thread(target=_supervise, args=(up,), daemon=True)
    _watcher.start()


def _launch() -> bool:
    """Start cloudflared once (named or quick) and record it. Caller holds _lock."""
    global _tunnel_url, _pid
    from tunnel import start_cloudflared, start_named_tunnel

    if _stop.is_set():
        return False
    if _pid and not _let_go(_pid):  # never run two tunnels at once
        log.warning(f"tunnel pid {_pid} did not stop; not starting another yet")
        return False
    tunnel_token = os.environ.get("CLOUDFLARE_TUNNEL_TOKEN")
    tunnel_url = os.environ.get("CLOUDFLARE_TUNNEL_URL")
    logf = _log_path()
    _tunnel_url, _pid = "", None
    try:
        if tunnel_token and tunnel_url:
            # Named tunnel — permanent URL, pre-configured on Cloudflare
            result = start_named_tunnel(token=tunnel_token, host_header=None, log_path=logf)
            url, kind = tunnel_url, "named"
        else:
            # Quick tunnel — random URL, zero config (a restart gets a new one)
            result = start_cloudflared(port=7777, host_header=None, log_path=logf)
            url, kind = result["url"], "quick"
        _tunnel_url, _pid = url, result["pid"]
        _write_state({"pid": _pid, "url": url, "type": kind})
    except (RuntimeError, OSError) as e:
        log.error(f"tunnel failed: {e}")
        if _pid and _let_go(_pid):  # started but not recorded: keep it until stopped
            _pid = None
        _tunnel_url = ""
        with contextlib.suppress(OSError):
            _write_state({})
        return False
    log.info(f"{kind} tunnel ready: {url}")
    return True


def _log_path() -> str:
    """One log for every restart, kept out of the data root and its backups."""
    global _log_dir
    if _log_dir is None:
        _log_dir = tempfile.mkdtemp(prefix="woltspace-tunnel-")
    return os.path.join(_log_dir, "tunnel.log")


def _let_go(pid: int) -> bool:
    """Stop our child `pid`. True only once it has been reaped, so it is gone.

    It is our own unreaped child, so its pid cannot be recycled and waitpid
    answers without ps: SIGTERM, a short grace, then SIGKILL.
    """
    try:
        if os.waitpid(pid, os.WNOHANG)[0]:
            return True
        os.kill(pid, signal.SIGTERM)
        deadline = _clock() + _REAP_S
        while _clock() < deadline:
            time.sleep(0.1)
            if os.waitpid(pid, os.WNOHANG)[0]:
                return True
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        return True
    except ChildProcessError:  # not ours to wait on any more: already reaped
        return True
    except OSError as e:  # the kill failed: keep holding the pid
        log.warning(f"could not stop tunnel pid {pid}: {e}")
        return False


def _alive() -> bool:
    """An exited child is a zombie until reaped, and still answers kill(pid, 0)."""
    from tunnel import is_cloudflared
    if not _pid:
        return False
    try:
        if os.waitpid(_pid, os.WNOHANG)[0]:  # it exited; now reaped
            return False
    except ChildProcessError:
        return False
    return is_cloudflared(_pid)


def tunnel_watch() -> dict:
    """What the watcher is doing, for /health: never read from or written to a file."""
    if _stood_down:
        return {"state": "stood down", "reason": "another instance owns it"}
    if _stop.is_set():
        return {"state": "stood down", "reason": "the lodge is stopping"}
    retry_at = _retry_at
    if retry_at is not None:
        return {"state": "restarting", "retry_in": max(0, round(retry_at - _clock()))}
    return {"state": "up" if _pid else ""}


def _supervise(up: bool) -> None:
    """Restart cloudflared whenever it is gone, until stop_tunnel()."""
    global _retry_at, _stood_down
    delay = _BACKOFF_START_S
    up_since = _clock() if up else None
    _stood_down = False
    while True:
        _retry_at = None if up_since is not None else _clock() + delay
        if _stop.wait(_POLL_S if up_since is not None else delay):
            return
        if up_since is not None:
            if _alive():
                if _clock() - up_since >= _STABLE_S:
                    delay = _BACKOFF_START_S
                continue
            log.warning(f"tunnel exited; restarting in {delay:.0f}s")
            up_since = None
            continue
        if _owned_elsewhere(_read_state()):  # another instance took over
            _retry_at, _stood_down = None, True
            return
        with _lock:
            launched = _launch()
        delay = min(delay * 2, _BACKOFF_CAP_S)
        if launched:
            up_since = _clock()
        elif not _stop.is_set():
            log.warning(f"tunnel restart failed; retrying in {delay:.0f}s")


def _owned_elsewhere(state: dict) -> bool:
    owner = state.get("instance_id")
    mine = os.environ.get("WOLTSPACE_INSTANCE_ID", "")
    return bool(owner and mine and owner != mine)


def stop_tunnel():
    """Stop the lodge tunnel. Called at server shutdown.

    Only ever tears down a tunnel this instance started. An unstamped record
    predates the stamp and is treated as ours for compatibility; one carrying
    somebody else's id is left exactly as found.
    """
    _import_lib()
    from tunnel import stop_cloudflared

    # Stop the watcher first. A launch already in flight finishes under the
    # lock and records its pid, so the state read below names it; no launch
    # starts after this.
    _stop.set()
    with _lock:
        pass
    state = _read_state()
    owner = state.get("instance_id")
    mine = os.environ.get("WOLTSPACE_INSTANCE_ID", "")
    if owner and mine and owner != mine:
        log.warning(
            f"leaving tunnel state alone: started by instance {owner}, not {mine}"
        )
        return

    if state.get("pid") and state["pid"] != _pid:  # our own child: only _let_go, it may be reaped
        stop_cloudflared(state["pid"])  # validated: the record may name an older run
    if _pid and not _let_go(_pid):  # still running: the next boot's check stops it
        with contextlib.suppress(OSError):
            _write_state({**state, "pid": _pid})
        return

    TUNNEL_STATE_FILE.unlink(missing_ok=True)
