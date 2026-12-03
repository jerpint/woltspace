"""
Woltspace app schema — defines the woltspace.json manifest.

Usage:
    from apps import WoltspaceApp, load_app, discover_apps
    from apps import app_dir, start_app, stop_app, running_apps

    app = load_app("/workspace/wolts/apps/forj")
    all_apps = discover_apps()
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import signal
import subprocess
import time
from collections import Counter
from contextlib import closing, contextmanager
from pathlib import Path

from pydantic import BaseModel, Field

import app_ports
import lodge_db
from env_compat import get_env
from paths import space_apps_dir
from tunnel import start_cloudflared, stop_cloudflared

WOLTS_DIR = Path(get_env("WOLTSPACE_WOLTS_DIR", "/workspace/wolts"))
APPS_DIR = WOLTS_DIR / "apps"
LEGACY_PROJECTS_DIR = WOLTS_DIR / "projects"  # deprecated — still discovered for backwards compat

VALID_STACKS = {"python", "vite", "node", "html"}

MANIFEST = "woltspace.json"

# Running app state is the apps_running table; app logs stay in .space/apps/
_RUNNING_STATE_DIR = space_apps_dir(WOLTS_DIR)

# Credentials of the lodge's own services: the chat adapters, the GitHub bot,
# the Cloudflare tunnel and API. They are loaded into the lodge's environment
# for those services, and an app would otherwise inherit them all. An app that
# really needs one keeps its own copy in its own .env.
LODGE_ONLY_ENV_PREFIXES = ("TELEGRAM_", "SLACK_", "GITHUB_APP_", "CLOUDFLARE_")
# The owner's own Claude Code login, for wolt sessions only.
LODGE_ONLY_ENV_KEYS = frozenset({"CLAUDE_CODE_OAUTH_TOKEN"})


def app_environment(**extra: str) -> dict[str, str]:
    """The environment an app process starts with: the lodge's, minus its
    service credentials, plus `extra`."""
    env = {
        key: value for key, value in os.environ.items()
        if not key.upper().startswith(LODGE_ONLY_ENV_PREFIXES)
        and key.upper() not in LODGE_ONLY_ENV_KEYS
    }
    env.update(extra)
    return env


# Wolt type emojis — reserved, never used as random defaults
WOLT_EMOJIS = {"🦫", "🦝", "🦦", "🐺", "🐶", "🕷️", "🐻", "🐼"}

# Forest creatures — used as random defaults for new apps
FOREST_EMOJIS = ["🦅", "🦉", "🐿️", "🦊", "🐝", "🦌", "🐾", "🐸", "🦋", "🐛", "🪲", "🐞"]


def random_emoji() -> str:
    """Pick a random forest creature emoji for a new app."""
    import random
    return random.choice(FOREST_EMOJIS)


class WoltspaceApp(BaseModel):
    """v0.1 woltspace.json schema.

    Every app lives in wolts/apps/<name>/woltspace.json.
    App names are globally unique. Keeper tracks ownership.
    Null fields = explicit todos. Can't start an app with start=None.
    """

    woltspace_version: str = Field(default="0.1", description="Schema version")
    name: str = Field(description="App name (globally unique, matches directory name)")
    description: str | None = Field(default=None, description="What the app does")
    stack: str | None = Field(default=None, description="Tech stack: python, vite, node, html")
    install: str | None = Field(default=None, description="Install command (e.g. 'npm install', 'uv sync')")
    start: str | None = Field(default=None, description="Start command (e.g. 'node server.js'). Null = can't start.")
    port: int | None = Field(default=None, strict=True, ge=1024, le=65535, description="Preferred initial server port")
    source: str | None = Field(default=None, description="Origin wolt if cloned/forked, null if created locally")
    keeper: str = Field(description="Owning wolt name")
    emoji: str = Field(default_factory=random_emoji, description="App emoji for display")
    public: bool = Field(default=False, description="Whether this app should be publicly shared via tunnel")

    def can_start(self) -> bool:
        """App can only start if it has a start command."""
        return self.start is not None


def load_app(app_path: str | Path) -> WoltspaceApp | None:
    """Load a woltspace.json from an app directory. Returns None if missing or invalid."""
    manifest = Path(app_path) / MANIFEST
    if not manifest.exists():
        return None
    try:
        data = json.loads(manifest.read_text())
        return WoltspaceApp(**data)
    except (json.JSONDecodeError, Exception):
        return None


def discover_apps() -> list[WoltspaceApp]:
    """Scan wolts/apps/ and wolts/projects/ (legacy) for all apps with woltspace.json manifests."""
    apps = []
    seen_names: set[str] = set()
    # Primary: wolts/apps/
    for search_dir in (APPS_DIR, LEGACY_PROJECTS_DIR):
        if not search_dir.exists():
            continue
        for manifest in sorted(search_dir.glob("*/" + MANIFEST)):
            app = load_app(manifest.parent)
            if app and app.name not in seen_names:
                seen_names.add(app.name)
                apps.append(app)
    return apps


def app_dir(name: str) -> Path:
    """Get the directory for an app. Checks wolts/apps/ first, falls back to wolts/projects/."""
    primary = APPS_DIR / name
    if primary.exists():
        return primary
    legacy = LEGACY_PROJECTS_DIR / name
    if legacy.exists():
        return legacy
    # Default to the new location for new apps
    return primary


def get_app(name: str) -> WoltspaceApp | None:
    """Load a specific app by name."""
    return load_app(app_dir(name))


# --- Running state ---


def app_log_file(name: str) -> Path:
    """Return the package-owned log path for an app process."""
    return _RUNNING_STATE_DIR / f"{name}.log"


def _all_states() -> list[dict]:
    with closing(lodge_db.connect(WOLTS_DIR)) as conn:
        rows = conn.execute("SELECT name, record FROM apps_running ORDER BY name").fetchall()
    # The row's name wins: an old record without one must not stop a loop.
    return [{**json.loads(row["record"]), "name": row["name"]} for row in rows]


def _read_state(name: str) -> dict | None:
    with closing(lodge_db.connect(WOLTS_DIR)) as conn:
        row = conn.execute("SELECT record FROM apps_running WHERE name=?", (name,)).fetchone()
    return json.loads(row["record"]) if row else None


_INSERT_STATE = ("INSERT{} INTO apps_running (name, pid, port, tunnel_pid, tunnel_url, keeper,"
                 " started_at, record) VALUES (?, ?, ?, ?, ?, ?, ?, ?)")


def _state_row(name: str, state: dict) -> tuple:
    return (name, state.get("pid"), state.get("port"), state.get("tunnel_pid"),
            state.get("tunnel_url"), state.get("keeper"), int(time.time()), json.dumps(state))


def _write_state(name: str, state: dict) -> None:
    with lodge_db.write(WOLTS_DIR) as conn:
        conn.execute(
            _INSERT_STATE.format("") +
            " ON CONFLICT(name) DO UPDATE SET pid=excluded.pid, port=excluded.port,"
            " tunnel_pid=excluded.tunnel_pid, tunnel_url=excluded.tunnel_url,"
            " keeper=excluded.keeper, record=excluded.record",
            _state_row(name, state),
        )


def import_apps(conn, wolts_dir) -> tuple[dict, list[Path]]:
    """Import .space/apps/<name>.json from older releases; a row already here wins.

    lodge_db.run_imports retires the files it returns; the .log files stay.
    """
    counts = {"imported": 0, "skipped": 0}
    files = sorted(space_apps_dir(Path(wolts_dir)).glob("*.json"))
    for path in files:
        try:
            state = json.loads(path.read_text())
        except (OSError, ValueError) as exc:
            print(f"[apps] import: skipping unreadable {path}: {exc}")
            counts["skipped"] += 1
            continue
        cursor = conn.execute(_INSERT_STATE.format(" OR IGNORE"), _state_row(path.stem, state))
        counts["imported" if cursor.rowcount else "skipped"] += 1
    return counts, files


def _clear_state(name: str) -> None:
    with lodge_db.write(WOLTS_DIR) as conn:
        conn.execute("DELETE FROM apps_running WHERE name=?", (name,))


def _proc_stat(pid: int) -> list[str] | None:
    """/proc/<pid>/stat fields from the state letter on, or None when they can't be read."""
    try:
        text = Path(f"/proc/{int(pid)}/stat").read_text()
        fields = text[text.rindex(")") + 2:].split()  # [0] state, [2] pgrp, [19] start time
        int(fields[2])
        fields[19]
    except (OSError, ValueError, IndexError):
        return None
    return fields


_PROCFS = Path("/proc/self/stat").exists()


def _is_pid_alive(pid: int) -> bool:
    """False only when the process is shown to be gone: no such pid, or a zombie.

    Anything we can't read counts as alive.
    """
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass  # e.g. another user's process: it exists
    stat = _proc_stat(pid) if _PROCFS else None
    return stat is None or stat[0] != "Z"


def _ps(pid: int, fields: str) -> str:
    """`ps -o <fields>` for one pid, in a fixed locale and zone so its dates compare; "" on failure."""
    try:
        return subprocess.run([os.environ.get("WOLTSPACE_PS_BIN", "ps"), "-ww", "-o", fields, "-p", str(pid)],
                              capture_output=True, text=True, timeout=5, check=False,
                              env={**os.environ, "LC_ALL": "C", "TZ": "UTC"}).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _identity(pid: int) -> tuple[int, str] | None:
    """(process group, start time) of `pid`, or None when it can't be read."""
    if _PROCFS:
        stat = _proc_stat(pid)
        return (int(stat[2]), stat[19]) if stat else None
    out = _ps(pid, "pgid=,lstart=").split()  # macOS: no procfs, but ps reports both
    try:
        return (int(out[0]), " ".join(out[1:])) if len(out) > 1 else None
    except ValueError:
        return None


def _lsof_cwd(pid: int) -> str:
    """Working directory of one process on systems without procfs, or "" on failure."""
    try:
        result = subprocess.run(["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"],
                                capture_output=True, text=True, errors="replace", timeout=5, check=True,
                                env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return ""
    return next((line[1:] for line in result.stdout.splitlines() if line.startswith("n/")), "")


def _reap_own(pid: int, started) -> None:
    """Collect our own exited app, never another child: only a pid with the recorded start time."""
    identity = _identity(pid) if pid and pid > 0 and started is not None else None
    if identity and identity[1] == str(started):
        try:
            os.waitpid(pid, os.WNOHANG)
        except OSError:
            pass  # not our child


def _is_own_app(name: str, state: dict) -> bool | None:
    """Whether the recorded pid is still the app we started: pids are reused after a restart.

    True: ours. False: gone, or provably another process (another process group, or another
    recorded start time). None: alive, but not provable either way (unreadable identity, or a
    record from before start times were saved that the working folder can't confirm): it is
    never signalled and nothing is started over it.
    Every app starts as its own process group leader. A record with `started` must match
    the process start time. An older record is confirmed only by its working folder;
    it then gets `started`, once. Its command line proves nothing: another app may run the same.
    """
    pid = state.get("pid") or 0
    _reap_own(pid, state.get("started"))
    if not _is_pid_alive(pid):
        return False
    identity = _identity(pid)
    if not identity:
        return None
    if identity[0] != pid:
        return False
    if state.get("started") is not None:
        return identity[1] == str(state["started"])
    confirmed = False
    try:  # inside the app folder is ours; elsewhere proves nothing (an app may cd away)
        cwd = os.readlink(f"/proc/{pid}/cwd") if _PROCFS else _lsof_cwd(pid)
        confirmed = bool(cwd) and Path(cwd).is_relative_to(app_dir(name).resolve())
    except OSError:
        pass
    if not confirmed:
        return None
    state["started"] = identity[1]
    _write_state(name, state)
    return True


def _owns_listener(name, state):
    """Require every listening socket on this port to belong to the app group."""
    if _is_own_app(name, state) is not True:
        return False
    port, leader = state["port"], state["pid"]
    try:
        if not _PROCFS:
            result = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fp"],
                                    capture_output=True, text=True, timeout=2)
            pids = [int(line[1:]) for line in result.stdout.splitlines() if line.startswith("p")]
            return result.returncode == 0 and bool(pids) and all(os.getpgid(pid) == leader for pid in pids)
        sockets = set()
        for table in ("tcp", "tcp6"):
            path = Path("/proc/net") / table
            if table == "tcp6" and not path.exists():
                continue
            for line in path.read_text().splitlines()[1:]:
                fields = line.split()
                if fields[3] == "0A" and int(fields[1].split(":")[1], 16) == port:
                    sockets.add(f"socket:[{fields[9]}]")
        if not sockets:
            return False
        for proc in Path("/proc").iterdir():
            if not proc.name.isdecimal():
                continue
            try:
                if os.getpgid(int(proc.name)) != leader:
                    continue
                for fd in (proc / "fd").iterdir():
                    try:
                        sockets.discard(os.readlink(fd))
                    except FileNotFoundError:
                        continue
            except ProcessLookupError:
                continue
            except FileNotFoundError:
                continue
        return not sockets
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False


def _wait_for_listener(name, state, proc):
    port = state["port"]
    deadline = time.monotonic() + 15
    while not _owns_listener(name, state):
        if proc.poll() is not None:
            raise RuntimeError(f"{name} exited before binding assigned port {port}")
        if time.monotonic() >= deadline:
            if _is_own_app(name, state) is True:
                os.killpg(proc.pid, signal.SIGTERM)
            raise RuntimeError(f"{name} did not bind assigned port {port}")
        time.sleep(0.1)


def port_status():
    with closing(lodge_db.connect(WOLTS_DIR)) as conn:
        return (dict(conn.execute("SELECT name,port FROM app_ports")),
                dict(conn.execute("SELECT name,port FROM app_port_claims")))


def running_endpoint(name):
    state = _read_state(name)
    return state if state and _owns_listener(name, state) else None


def running_apps() -> list[dict]:
    """List all currently running apps with their state.

    State row semantics (intent model):
    - row present + PID alive = running
    - row present + PID dead  = wanted but down (apps_restore will respawn at next boot)
    - no row                  = explicitly off

    We do NOT delete stale rows here. Deletion only happens on explicit stop_app()
    or when the manifest is gone (cleaned up by apps_restore).
    """
    running = []
    for state in _all_states():
        if _owns_listener(state["name"], state):
            state["alive"] = True
            running.append(state)
    return running


def intended_apps() -> list[dict]:
    """List all apps the user has expressed intent to run (state row present).

    Returns state dicts with an added `alive` bool indicating actual running status.
    Used by apps_restore() and by callers that want to show stale-intent apps.
    """
    intended = []
    for state in _all_states():
        state["alive"] = _is_own_app(state["name"], state) is not False
        intended.append(state)
    return intended


@contextmanager
def _lifecycle_lock(name):
    _RUNNING_STATE_DIR.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(name.encode()).hexdigest()
    with (_RUNNING_STATE_DIR / f"{key}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _reconcile_ports():
    """Snapshot the pre-upgrade manifests once, before admitting new allocations."""
    marker = "app_ports_reconciled"
    with closing(lodge_db.connect(WOLTS_DIR)) as conn:
        if conn.execute("SELECT 1 FROM meta WHERE key=?", (marker,)).fetchone():
            return
    claims = {}
    for app in discover_apps():
        if app.can_start() and app.port is not None:
            claims[app.name] = app.port
    uncertain = set()
    verified = {}
    for state in _all_states():
        if state.get("port"):
            claims[state["name"]] = state["port"]
            if _owns_listener(state["name"], state):
                verified.setdefault(state["port"], []).append(state["name"])
            elif _is_own_app(state["name"], state) is not False:
                uncertain.add(state["name"])
    reserved = app_ports.reserved_ports()
    counts = Counter(claims.values())
    occupied = {port for port in counts if not app_ports.available(port)}
    with lodge_db.write(WOLTS_DIR) as conn:
        if conn.execute("SELECT 1 FROM meta WHERE key=?", (marker,)).fetchone():
            return
        for name, port in claims.items():
            conflict = (name in uncertain or port in occupied or port in reserved
                        or counts[port] > 1)
            if verified.get(port) == [name]:
                conflict = False
            table = "app_port_claims" if conflict else "app_ports"
            conn.execute(f"INSERT INTO {table}(name,port) VALUES (?,?)", (name, port))
        conn.execute("INSERT INTO meta VALUES (?, '1')", (marker,))


def reassign_app_port(name, port):
    with _lifecycle_lock(name):
        if not get_app(name):
            raise ValueError(f"App {name} not found")
        _reconcile_ports()
        if _read_state(name):
            raise RuntimeError(f"Stop {name} before reassigning its port")
        return app_ports.reserve(WOLTS_DIR, name, port, exact=True)


def start_app(name: str) -> dict:
    with _lifecycle_lock(name):
        _reconcile_ports()
        return _start_app(name)


def _start_app(name: str) -> dict:
    """Start an app's dev server. Returns state dict with port and pid.

    Reuse the lodge assignment or reserve a port on first start.
    """
    app = get_app(name)
    if not app:
        raise ValueError(f"App {name} not found")
    if not app.can_start():
        raise ValueError(f"App {name} has no start command")

    # Check if already running
    existing = _read_state(name)
    if existing and _is_own_app(name, existing) is not False:
        if _owns_listener(name, existing):
            return existing
        raise RuntimeError(f"Cannot confirm the listener for {name}")

    port = app_ports.reserve(WOLTS_DIR, name, app.port)
    if not app_ports.available(port):
        raise RuntimeError(f"Assigned port {port} for {name} is occupied")

    work_dir = app_dir(name)

    # Auto-install if node_modules is missing and install command is defined
    # Covers first-start after a container rebuild (node_modules cleared in entrypoint)
    if app.install and app.stack in ("node", "vite"):
        nm = work_dir / "node_modules"
        if not nm.exists():
            subprocess.run(
                app.install, shell=True, cwd=str(work_dir), check=True,
                env=app_environment(),
            )

    # Start the process with PORT env var
    env = app_environment(PORT=str(port))
    _RUNNING_STATE_DIR.mkdir(parents=True, exist_ok=True)
    log_handle = app_log_file(name).open("ab", buffering=0)
    try:
        proc = subprocess.Popen(
            app.start,
            shell=True,
            cwd=str(work_dir),
            env=env,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    finally:
        log_handle.close()

    state = {
        "name": name,
        "keeper": app.keeper,
        "port": port,
        "pid": proc.pid,
        "start_command": app.start,
    }
    identity = _identity(proc.pid)
    if identity:
        state["started"] = identity[1]
    _wait_for_listener(name, state, proc)
    _write_state(name, state)

    # Auto-share if public=true and sharing is enabled
    if app.public and SHARING_ENABLED:
        try:
            share_result = share_app(name)
            state["tunnel_url"] = share_result.get("tunnel_url")
            state["tunnel_pid"] = share_result.get("pid")
        except Exception:
            pass  # Non-fatal — app starts even if tunnel fails

    return state


def apps_restore() -> list[dict]:
    """Restore apps on container boot.

    For each apps_running row:
    - Manifest missing  → orphan, delete the row
    - PID alive         → leave it (survived the restart)
    - PID dead          → respawn via start_app()

    Returns a summary list of actions for logging.
    """
    _reconcile_ports()
    actions = []
    for state in _all_states():
        name = state["name"]

        # Manifest gone — app was removed while container was down
        if get_app(name) is None:
            _clear_state(name)
            actions.append({"name": name, "action": "orphan-cleaned"})
            print(f"[apps] orphan {name} cleaned (no manifest)")
            continue

        pid = state.get("pid")
        own = _is_own_app(name, state)
        if own:
            actions.append({"name": name, "action": "survived", "pid": pid})
            print(f"[apps] {name} survived (pid {pid})")
            continue
        if own is None:
            actions.append({"name": name, "action": "unverified", "pid": pid})
            print(f"[apps] {name}: pid {pid} is alive but can't be shown to be this app; left as is")
            continue

        # Dead PID — respawn
        try:
            new_state = start_app(name)
            actions.append({"name": name, "action": "restored", "pid": new_state["pid"]})
            print(f"[apps] restored {name} on port {new_state['port']} (new pid {new_state['pid']})")
        except Exception as e:
            actions.append({"name": name, "action": "restore-failed", "error": str(e)})
            print(f"[apps] restore failed for {name}: {e}")
    return actions


def stop_app(name: str) -> bool:
    with _lifecycle_lock(name):
        return _stop_app(name)


def _stop_app(name: str) -> bool:
    """Stop a running app. Also kills any active tunnel. Returns True if it was running."""
    state = _read_state(name)
    if not state:
        return False
    pid = state.get("pid")
    own = _is_own_app(name, state)
    if own is None:  # alive, unverifiable: touch nothing, keep the record
        raise RuntimeError(f"Can't confirm that pid {pid} is still {name}, so it was not stopped."
                           f" Stop that process yourself if it is {name}, then stop {name} again.")
    # Kill tunnel first if running
    tunnel_pid = state.get("tunnel_pid")
    if tunnel_pid:
        stop_cloudflared(tunnel_pid)
    # Kill the app process
    if own:
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        except OSError:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
    elif _is_pid_alive(pid):
        print(f"[apps] {name}: pid {pid} is another process now; not signalled, state cleared."
              f" If the app is still running, port {state.get('port')} may still be in use.")
    _clear_state(name)
    return True


def restart_app(name: str) -> dict:
    with _lifecycle_lock(name):
        _reconcile_ports()
        return _restart_app(name)


def _restart_app(name: str) -> dict:
    """Restart an app through the same lifecycle primitives as start/stop."""
    if not get_app(name):
        raise ValueError(f"App {name} not found")
    previous = _read_state(name) or {}
    previous_pid = previous.get("pid", 0) if _is_own_app(name, previous) else 0
    _stop_app(name)
    deadline = time.monotonic() + 5
    while previous_pid and time.monotonic() < deadline:
        _reap_own(previous_pid, previous.get("started"))
        if not _is_pid_alive(previous_pid):
            break
        time.sleep(0.05)
    if previous_pid and _is_pid_alive(previous_pid):
        raise RuntimeError(f"App {name} is still stopping")
    state = _start_app(name)
    if not _is_pid_alive(state.get("pid", 0)):
        raise RuntimeError(f"App {name} failed to stay running")
    return state


def set_app_keeper(name: str, keeper: str) -> WoltspaceApp:
    """Atomically update the keeper in an app manifest."""
    path = app_dir(name) / MANIFEST
    app = get_app(name)
    if not app:
        raise ValueError(f"App {name} not found")
    data = json.loads(path.read_text())
    data["keeper"] = keeper
    updated = WoltspaceApp(**data)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(updated.model_dump(), indent=2) + "\n")
    os.replace(tmp, path)
    state = _read_state(name)
    if state:
        state["keeper"] = keeper
        _write_state(name, state)
    return updated


# --- Sharing (cloudflared tunnels) ---

# Env var kill switch — if set to anything falsy, sharing is disabled entirely.
# Default: sharing is enabled (no env var needed).
SHARING_ENABLED = os.environ.get("WOLTSPACE_SHARING_ENABLED", "1").lower() not in ("0", "false", "no", "off")


def _check_sharing_enabled():
    """Raise if sharing is disabled by env var."""
    if not SHARING_ENABLED:
        raise RuntimeError("Sharing is disabled (WOLTSPACE_SHARING_ENABLED=0)")


def _get_subdomain_url(app_name: str) -> str | None:
    """Return the wildcard subdomain URL for an app, or None if not available."""
    tunnel_url = os.environ.get("CLOUDFLARE_TUNNEL_URL", "")
    if not tunnel_url:
        return None
    from urllib.parse import urlparse
    parsed = urlparse(tunnel_url)
    hostname = parsed.hostname or ""
    parts = hostname.split(".", 1)
    if len(parts) != 2:
        return None
    return f"{parsed.scheme}://{app_name}.{parts[1]}"


def share_app(name: str) -> dict:
    """Share an app publicly.

    With a named tunnel + custom domain: returns the subdomain URL
    (e.g. corework.woltspace.com) — no per-app tunnel needed.

    Without a custom domain: falls back to a per-app quick tunnel
    with --http-host-header localhost for Vite 6+ compatibility.

    Stores tunnel_pid and tunnel_url in the app's apps_running row.
    Also sets public=true in woltspace.json.
    Returns dict with tunnel_url and pid.
    Raises ValueError if app is not running.
    Raises RuntimeError if sharing is disabled or tunnel fails.
    """
    _check_sharing_enabled()

    state = _read_state(name)
    if not state:
        raise ValueError(f"App {name} is not running")

    if not _owns_listener(name, state):
        raise RuntimeError(f"Cannot verify the listener for {name}")

    # Subdomain routing: stable URL, no per-app tunnel needed
    subdomain_url = _get_subdomain_url(name)
    if subdomain_url:
        state["tunnel_url"] = subdomain_url
        state["tunnel_pid"] = None
        _write_state(name, state)
        _set_public(name, True)
        return {"tunnel_url": subdomain_url, "pid": None}

    # Fallback: per-app quick tunnel
    port = state["port"]

    # Return existing tunnel if still alive
    tunnel_pid = state.get("tunnel_pid")
    if tunnel_pid and _is_pid_alive(tunnel_pid):
        return {
            "tunnel_url": state.get("tunnel_url", ""),
            "pid": tunnel_pid,
        }

    result = start_cloudflared(port=port, host_header="localhost")

    state["tunnel_pid"] = result["pid"]
    state["tunnel_url"] = result["url"]
    _write_state(name, state)

    # Persist public=true in woltspace.json
    _set_public(name, True)

    return {"tunnel_url": result["url"], "pid": result["pid"]}


def unshare_app(name: str) -> bool:
    """Stop the cloudflared tunnel for an app.

    Sets public=false in woltspace.json.
    Returns True if a tunnel was running and stopped.
    """
    state = _read_state(name)
    if not state:
        return False

    tunnel_pid = state.get("tunnel_pid")
    stopped = stop_cloudflared(tunnel_pid) if tunnel_pid else False

    state["tunnel_pid"] = None
    state["tunnel_url"] = None
    _write_state(name, state)

    # Persist public=false in woltspace.json
    _set_public(name, False)

    return stopped or tunnel_pid is not None


def unshare_all_apps() -> list[str]:
    """Panic button — stop ALL cloudflared tunnels across all apps.

    Returns list of app names that were unshared.
    """
    unshared = []
    for state in _all_states():
        name = state["name"]
        tunnel_pid = state.get("tunnel_pid")
        try:
            if tunnel_pid and stop_cloudflared(tunnel_pid):
                state["tunnel_pid"] = None
                state["tunnel_url"] = None
                _write_state(name, state)
                _set_public(name, False)
                unshared.append(name)
        except (json.JSONDecodeError, OSError):
            continue
    return unshared


def _set_public(name: str, public: bool) -> None:
    """Update the public field in an app's woltspace.json."""
    manifest = app_dir(name) / MANIFEST
    if not manifest.exists():
        return
    try:
        data = json.loads(manifest.read_text())
        data["public"] = public
        manifest.write_text(json.dumps(data, indent=2) + "\n")
    except (json.JSONDecodeError, OSError):
        pass
