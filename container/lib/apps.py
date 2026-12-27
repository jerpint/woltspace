"""
Woltspace app schema — defines the woltspace.json manifest.

Usage:
    from apps import WoltspaceApp, load_app, discover_apps
    from apps import app_dir, start_app, stop_app, running_apps

    app = load_app("/workspace/wolts/apps/forj")
    all_apps = discover_apps()
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

import flag_parse
import lodge_db
import proc_identity
from env_compat import get_env
from paths import space_apps_dir
from settings_files import SettingsCorruptError, edit_json
from tunnel import process_executable, start_cloudflared, stop_cloudflared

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
    port: int = Field(description="Fixed port for this app's dev server")
    source: str | None = Field(default=None, description="Origin wolt if cloned/forked, null if created locally")
    keeper: str = Field(description="Owning wolt name")
    emoji: str = Field(default_factory=random_emoji, description="App emoji for display")
    public: bool = Field(default=False, description="Whether this app should be publicly shared via tunnel")
    tailnet: bool = Field(default=False, description="Whether this app answers on the lodge's opted-in names, at its own port")
    wolt_button: bool = Field(default=False, description="Whether the app's pages may show the wolt button, which opens the Lodge chat (private apps only)")
    cloudflare: bool | None = Field(default=None, description="Whether this app answers on the lodge's Cloudflare tunnel domain (null/absent = legacy rule)")

    @field_validator("public", "tailnet", "wolt_button", mode="before")
    @classmethod
    def _public_flag(cls, value):
        """The lodge's one on/off rule; anything else is the default, off."""
        return flag_parse.enabled(value, False)

    @field_validator("cloudflare", mode="before")
    @classmethod
    def _cloudflare_flag(cls, value):
        """Null stays null (the legacy rule); a mistyped value is off, never null."""
        return None if value is None else flag_parse.enabled(value, False)

    def manifest(self) -> dict:
        """The fields to write back. `cloudflare` is left out until someone sets it; the
        other nulls are kept, they are explicit todos."""
        data = self.model_dump()
        if self.cloudflare is None:
            del data["cloudflare"]
        return data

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


_proc_stat, _ps = proc_identity.proc_stat, proc_identity.ps  # one implementation, shared
_PROCFS = proc_identity.PROCFS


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
        if _is_own_app(state["name"], state) is not False:
            state["alive"] = True
            running.append(state)
    return running


def running_app(name: str) -> dict | None:
    """One running app's state, or None. Checks that app only, so its cost does not grow with the
    number of apps: `running_apps` reads every app's process, which on systems without procfs
    starts a program per app."""
    state = _read_state(name)
    if not state:
        return None
    state["name"] = name
    if _is_own_app(name, state) is False:
        return None
    state["alive"] = True
    return state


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


def start_app(name: str) -> dict:
    """Start an app's dev server. Returns state dict with port and pid.

    Uses the port declared in woltspace.json — no dynamic allocation.
    """
    app = get_app(name)
    if not app:
        raise ValueError(f"App {name} not found")
    if not app.can_start():
        raise ValueError(f"App {name} has no start command")

    # Check if already running
    existing = _read_state(name)
    if existing and _is_own_app(name, existing) is not False:
        return existing

    # Use port from manifest — check for conflicts with running apps
    port = app.port
    for r in running_apps():
        if r["port"] == port:
            raise RuntimeError(f"Port {port} already in use by running app '{r['name']}'")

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
    _write_state(name, state)

    # Auto-share if public=true, unless sharing or Cloudflare is off for it
    if app.public and SHARING_ENABLED and app.cloudflare is not False and not is_restored_copy():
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
    actions = []
    for state in _all_states():
        name = state["name"]

        # Manifest gone — app was removed while container was down
        app = get_app(name)
        if app is None:
            _clear_state(name)
            actions.append({"name": name, "action": "orphan-cleaned"})
            print(f"[apps] orphan {name} cleaned (no manifest)")
            continue

        pid = state.get("pid")
        own = _is_own_app(name, state)
        if own:
            if ((not SHARING_ENABLED or app.cloudflare is False or is_restored_copy())
                    and (state.get("tunnel_pid") or state.get("tunnel_url"))):
                # Sharing was turned off while the app kept running: its share goes too.
                try:
                    _end_share(name, state)
                except RuntimeError as e:  # the record stays, so the next boot tries again
                    print(f"[apps] {e}")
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
    """Restart an app through the same lifecycle primitives as start/stop."""
    if not get_app(name):
        raise ValueError(f"App {name} not found")
    previous = _read_state(name) or {}
    previous_pid = previous.get("pid", 0) if _is_own_app(name, previous) else 0
    stop_app(name)
    deadline = time.monotonic() + 5
    while previous_pid and time.monotonic() < deadline:
        _reap_own(previous_pid, previous.get("started"))
        if not _is_pid_alive(previous_pid):
            break
        time.sleep(0.05)
    if previous_pid and _is_pid_alive(previous_pid):
        raise RuntimeError(f"App {name} is still stopping")
    state = start_app(name)
    if not _is_pid_alive(state.get("pid", 0)):
        raise RuntimeError(f"App {name} failed to stay running")
    return state


def set_app_keeper(name: str, keeper: str) -> WoltspaceApp:
    """Atomically update the keeper in an app manifest."""
    path = app_dir(name) / MANIFEST
    try:
        with edit_json(path, allow_missing=False) as data:
            data["keeper"] = keeper
            updated = WoltspaceApp(**data)
            data.clear()
            data.update(updated.manifest())
    except FileNotFoundError:
        raise ValueError(f"App {name} not found") from None
    state = _read_state(name)
    if state:
        state["keeper"] = keeper
        _write_state(name, state)
    return updated


def is_restored_copy() -> bool:
    """A lodge made by `woltspace restore` keeps its source's manifests, not its reach."""
    return (WOLTS_DIR / ".space" / "platform" / "restored.json").is_file()


def tailnet_apps(reserved: frozenset[int] = frozenset()) -> dict[int, str]:
    """Manifest port -> name, for apps turned on for the lodge's opted-in names.

    A port two such apps claim, or one in `reserved`, belongs to neither.
    A restored copy has none.
    """
    if is_restored_copy():
        return {}
    by_port: dict[int, list[str]] = {}
    for app in discover_apps():
        if app.tailnet:
            by_port.setdefault(app.port, []).append(app.name)
    return {port: names[0] for port, names in by_port.items() if len(names) == 1 and port not in reserved}


def set_app_tailnet(name: str, on: bool, reserved: frozenset[int] = frozenset()) -> WoltspaceApp:
    """Turn an app on or off for the lodge's opted-in names. Atomic.

    Raises ValueError for an unknown app, RuntimeError when the app's port
    cannot be an address of its own.
    """
    path = app_dir(name) / MANIFEST
    current = get_app(name)
    if current is None:
        raise ValueError(f"App {name} not found")
    if on:
        if is_restored_copy():
            raise RuntimeError("this lodge is a restored copy and serves no app on its private names until it becomes the machine's lodge")
        if current.port in reserved:
            raise RuntimeError(f"port {current.port} is one of the lodge's own; give {name} another port")
        other = next((a.name for a in discover_apps() if a.tailnet and a.port == current.port and a.name != name), None)
        if other:
            raise RuntimeError(f"port {current.port} is already used by {other}; give {name} another port")
    try:
        with edit_json(path, allow_missing=False) as data:
            data["tailnet"] = bool(on)
            updated = WoltspaceApp(**data)
            data.clear()
            data.update(updated.manifest())
    except FileNotFoundError:
        raise ValueError(f"App {name} not found") from None
    return updated


# --- Cloudflare reach ---


class AppPolicyError(RuntimeError):
    """Refused by the app's own switch or by a restored copy, not by a failure."""


def app_cloudflare_enabled(app: WoltspaceApp, guests: Sequence[str] = ()) -> bool:
    """Whether an app answers on the tunnel domain at all, for its owner included.

    The one place the rule lives. An app nobody has set (`cloudflare` null or
    absent) is on only if it was already shared, publicly or with `guests`.
    """
    if is_restored_copy() or app.cloudflare is False:
        return False
    if app.cloudflare is True:
        return True
    return bool((app.public and SHARING_ENABLED) or guests)


def set_app_cloudflare(name: str, on: bool) -> WoltspaceApp:
    """Turn an app on or off for the lodge's Cloudflare address. Atomic.

    Off also ends its public share, running or stopped; the guest list is kept.
    Raises ValueError for an unknown app, AppPolicyError for "on" in a restored
    copy, RuntimeError when the app's quick tunnel would not stop.
    """
    if get_app(name) is None:
        raise ValueError(f"App {name} not found")
    if on and is_restored_copy():
        raise AppPolicyError("this lodge is a restored copy and serves no app on Cloudflare until it becomes the machine's lodge")
    try:
        with edit_json(app_dir(name) / MANIFEST, allow_missing=False) as data:
            data["cloudflare"] = bool(on)
            if not on:
                data["public"] = False
            updated = WoltspaceApp(**data)
    except FileNotFoundError:
        raise ValueError(f"App {name} not found") from None
    if not on:
        # A quick tunnel goes straight to the app's port, past every check of the lodge.
        state = _read_state(name)
        if state and (state.get("tunnel_pid") or state.get("tunnel_url")):
            _end_share(name, state)
    return updated


def keep_app_on_cloudflare(name: str) -> None:
    """Write the switch down for an app still on the legacy rule. A set switch stays as it is."""
    with edit_json(app_dir(name) / MANIFEST, allow_missing=False) as data:
        if data.get("cloudflare") is None:
            data["cloudflare"] = True


# --- Sharing (cloudflared tunnels) ---

# Env var kill switch — if set to anything falsy, sharing is disabled entirely.
# Default: sharing is enabled (no env var needed).
SHARING_ENABLED = flag_parse.enabled(os.environ.get("WOLTSPACE_SHARING_ENABLED"), True)


# cloudflared lets open requests finish after SIGTERM, up to 30 s
_TUNNEL_STOP_WAIT = 8.0


def _end_share(name: str, state: dict) -> None:
    """Stop an app's quick tunnel, if it has one, and forget the share.

    Raises RuntimeError, keeping the record, when the tunnel is still there.
    """
    tunnel_pid = state.get("tunnel_pid")
    if tunnel_pid:
        stop_cloudflared(tunnel_pid)
        deadline = time.monotonic() + _TUNNEL_STOP_WAIT
        # Gone, or shown to be another program (a reused pid); unreadable ("") counts as still there.
        while _is_pid_alive(tunnel_pid) and process_executable(tunnel_pid) in ("", "cloudflared"):
            if time.monotonic() >= deadline:
                raise RuntimeError(f"{name}'s public link is still closing (cloudflared pid {tunnel_pid}); try again")
            time.sleep(0.1)
    state["tunnel_pid"] = None
    state["tunnel_url"] = None
    _write_state(name, state)


def is_state_sharing(state: dict | None, app: WoltspaceApp | None = None) -> bool:
    """Whether an app's running state is publicly shared right now.

    A named-tunnel share has a subdomain URL and no tunnel process of its own;
    a quick-tunnel share counts only while its cloudflared is alive. An app
    whose Cloudflare switch is off, or a restored copy, shares nothing.
    """
    if not state or not SHARING_ENABLED or is_restored_copy():
        return False
    if app is not None and app.cloudflare is False:
        return False
    if not state.get("tunnel_url"):
        return False
    tunnel_pid = state.get("tunnel_pid")
    if tunnel_pid is not None:
        return bool(_is_pid_alive(tunnel_pid))
    return True


def has_live_quick_tunnel(state: dict | None) -> bool:
    """Whether the app's own quick tunnel is running, whatever its switches say: it goes straight
    to the app's port, so its link works until that process stops."""
    return bool(state and state.get("tunnel_url") and state.get("tunnel_pid")
                and _is_pid_alive(state["tunnel_pid"]))


CLOUDFLARE_OFF = "Cloudflare is off for this app; turn Cloudflare on first"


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
    Raises ValueError if app is unknown or not running.
    Raises AppPolicyError in a restored copy or when Cloudflare is off for the app.
    Raises RuntimeError if sharing is disabled or tunnel fails.
    """
    if is_restored_copy():
        raise AppPolicyError("this lodge is a restored copy and shares no app until it becomes the machine's lodge")
    app = get_app(name)
    if app is None:
        raise ValueError(f"App {name} not found")
    if app.cloudflare is False:
        raise AppPolicyError(CLOUDFLARE_OFF)
    _check_sharing_enabled()

    state = _read_state(name)
    if not state:
        raise ValueError(f"App {name} is not running")

    # Subdomain routing: stable URL, no per-app tunnel needed
    subdomain_url = _get_subdomain_url(name)
    if subdomain_url:
        state["tunnel_url"] = subdomain_url
        state["tunnel_pid"] = None
        _write_state(name, state)
        _publish(name, state)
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

    _publish(name, state)

    return {"tunnel_url": result["url"], "pid": result["pid"]}


def _publish(name: str, state: dict) -> None:
    """Persist public=true for a share just recorded, or take the share back when
    Cloudflare was turned off for the app while its tunnel was starting."""
    try:
        _set_public(name, True)
    except AppPolicyError:
        _end_share(name, state)
        raise


def unshare_app(name: str) -> bool:
    """Stop the cloudflared tunnel for an app.

    Sets public=false in woltspace.json.
    Returns True if a tunnel was running and stopped.
    """
    state = _read_state(name)
    if not state:
        return False

    tunnel_pid = state.get("tunnel_pid")
    had_tunnel_url = bool(state.get("tunnel_url"))
    stopped = stop_cloudflared(tunnel_pid) if tunnel_pid else False

    state["tunnel_pid"] = None
    state["tunnel_url"] = None
    _write_state(name, state)

    # Persist public=false in woltspace.json
    _set_public(name, False)

    return bool(stopped or tunnel_pid is not None or had_tunnel_url)


def unshare_all_apps() -> list[str]:
    """Panic button — end every app's share: quick tunnels and named-tunnel subdomains.

    Returns list of app names that were unshared.
    """
    unshared = []
    for state in _all_states():
        name = state["name"]
        tunnel_pid = state.get("tunnel_pid")
        tunnel_url = state.get("tunnel_url")
        if tunnel_pid is None and not tunnel_url:
            continue
        try:
            if tunnel_pid:
                stop_cloudflared(tunnel_pid)
            state["tunnel_pid"] = None
            state["tunnel_url"] = None
            _write_state(name, state)
            _set_public(name, False)
            unshared.append(name)
        except (json.JSONDecodeError, OSError):
            continue
    return unshared


def _set_public(name: str, public: bool) -> None:
    """Update the public field in an app's woltspace.json.

    An app still on the legacy rule was on Cloudflare because it was public, so
    its switch is written down as on: ending the share leaves it to its owner
    there. A switch that is off stays off, and refuses `public`.
    """
    try:
        with edit_json(app_dir(name) / MANIFEST, allow_missing=False) as data:
            switch = data.get("cloudflare")
            if public and switch is not None and not flag_parse.enabled(switch, False):
                raise AppPolicyError(CLOUDFLARE_OFF)
            was_public = flag_parse.enabled(data.get("public"), False) and SHARING_ENABLED
            if switch is None and (public or was_public):
                data["cloudflare"] = True
            data["public"] = public
    except (FileNotFoundError, SettingsCorruptError, OSError):
        pass
