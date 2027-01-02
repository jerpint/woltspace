"""Read-only native preflight with actionable remediation."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import flag_parse
from .layout import RuntimeLayout


@dataclass(frozen=True)
class DoctorCheck:
    name: str
    status: str
    detail: str
    remedy: str = ""

    @property
    def ok(self) -> bool:
        return self.status != "fail"

    def to_record(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "detail": self.detail,
            "remedy": self.remedy or None,
        }


def _writable_ancestor(path: Path) -> Path | None:
    candidate = path
    while not candidate.exists() and candidate != candidate.parent:
        candidate = candidate.parent
    return candidate if candidate.exists() else None


def _port_available(host: str, port: int) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
        return True
    except OSError:
        return False


# Kept in step with `container/lib/harness_auth.py`, which the container boot
# and the server share. Duplicated as a literal rather than imported: doctor
# runs before any layout has put `container/lib` on the path.
CLAUDE_TOKEN_VARS = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")


def _claude_token_in_env() -> bool:
    """Whether Claude Code would start logged in from the environment alone."""
    return any((os.environ.get(name) or "").strip() for name in CLAUDE_TOKEN_VARS)


def _path_python_check() -> DoctorCheck | None:
    """Describe an old ambient python without mistaking it for our runtime."""
    executable = shutil.which("python3")
    if not executable:
        return None
    try:
        output = subprocess.check_output(
            [executable, "-c", "import sys; print('.'.join(map(str, sys.version_info[:3])))"],
            text=True,
            timeout=5,
            stderr=subprocess.DEVNULL,
        ).strip()
        version = tuple(int(part) for part in output.split("."))
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if version >= (3, 11):
        return DoctorCheck("path-python", "pass", f"{executable} is Python {output}")
    return DoctorCheck(
        "path-python",
        "warn",
        f"{executable} is Python {output}; platform helpers use {sys.executable}",
        "Keep WOLTSPACE_PYTHON set to the lodge interpreter; do not use this python3 for platform helpers.",
    )


def _default_harness_check() -> DoctorCheck | None:
    name = (os.environ.get("WOLTSPACE_DEFAULT_HARNESS") or "").strip()
    if not name:
        return None
    try:
        from harnesses import HARNESSES
    except ImportError:
        return DoctorCheck(
            "default-harness", "warn", f"cannot validate {name!r}",
            "Reinstall Woltspace so its harness registry is available.",
        )
    if name in HARNESSES:
        return DoctorCheck("default-harness", "pass", f"{name} is registered")
    registered = ", ".join(sorted(HARNESSES))
    return DoctorCheck(
        "default-harness", "warn",
        f"WOLTSPACE_DEFAULT_HARNESS={name!r} is not registered",
        f"Use one of: {registered}. The first-run harness question will remain visible.",
    )


_FALLBACK_HARNESSES = ("claude", "codex", "opencode", "pi", "hermes")


def _harness_table() -> dict:
    """The harness registry, or {} when it cannot be imported."""
    try:
        from harnesses import HARNESSES
    except ImportError:
        return {}
    return HARNESSES


def _auth_paths(home: Path) -> dict[str, Path]:
    codex_home = Path(os.environ.get("CODEX_HOME", home / ".codex"))
    xdg_data = Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share"))
    pi_home = Path(os.environ.get("PI_CODING_AGENT_DIR", home / ".pi" / "agent"))
    hermes_home = Path(os.environ.get("HERMES_HOME", home / ".hermes"))
    return {
        "claude": home / ".claude" / ".credentials.json",
        "codex": codex_home / "auth.json",
        "opencode": xdg_data / "opencode" / "auth.json",
        "pi": pi_home / "auth.json",
        "hermes": hermes_home / "auth.json",
    }


def _hermes_config_key_envs(hermes_home: Path) -> set[str]:
    """Return any `key_env` names referenced in host ~/.hermes/config.yaml."""
    cfg_path = hermes_home / "config.yaml"
    if not cfg_path.is_file():
        return set()
    try:
        import yaml
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return set()
    if not isinstance(cfg, dict):
        return set()
    found: set[str] = set()
    provs = cfg.get("providers")
    if isinstance(provs, dict):
        for entry in provs.values():
            if isinstance(entry, dict) and isinstance(entry.get("key_env"), str) and entry["key_env"].strip():
                found.add(entry["key_env"].strip())
    customs = cfg.get("custom_providers")
    if isinstance(customs, list):
        for entry in customs:
            if isinstance(entry, dict) and isinstance(entry.get("key_env"), str) and entry["key_env"].strip():
                found.add(entry["key_env"].strip())
    model = cfg.get("model")
    if isinstance(model, dict) and isinstance(model.get("key_env"), str) and model["key_env"].strip():
        found.add(model["key_env"].strip())
    return found


def _hermes_dotenv_key(home: Path, env_vars: tuple[str, ...]) -> str | None:
    """Return the first provider key name set in host ~/.hermes/.env, without reading values.

    Only counts explicit Hermes auth_env names, `*_API_KEY` keys, or `key_env` names
    referenced by host ~/.hermes/config.yaml — never generic `*_TOKEN` vars like GITHUB_TOKEN.
    """
    hermes_home = Path(os.environ.get("HERMES_HOME", home / ".hermes"))
    dotenv_path = hermes_home / ".env"
    if not dotenv_path.is_file():
        return None
    wanted = set(env_vars) | _hermes_config_key_envs(hermes_home)
    try:
        for raw in dotenv_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            key, sep, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if sep and key and val and (key in wanted or key.endswith("_API_KEY")):
                return key
    except OSError:
        return None
    return None


def _claude_oauth_account_present(home: Path) -> bool:
    """Recognize Claude's non-secret account marker used with macOS Keychain."""
    if sys.platform != "darwin":
        return False
    try:
        config = json.loads((home / ".claude.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return (
        isinstance(config, dict)
        and isinstance(config.get("oauthAccount"), dict)
        and bool(config["oauthAccount"])
    )


class MountError(RuntimeError):
    """A container run is missing a mount it cannot work without."""

    def __init__(self, check: "DoctorCheck"):
        self.check = check
        super().__init__(f"{check.detail}. {check.remedy}")


def _really_writable(path: Path) -> bool:
    """Try it. `os.access(W_OK)` answers yes for uid 0 even on a read-only mount."""
    probe = path / ".woltspace-write-probe"
    try:
        probe.touch()
        probe.unlink()
        return True
    except OSError:
        return False


def container_mount_check(layout: RuntimeLayout) -> DoctorCheck:
    """The wolts directory is a host mount in container mode, never created here.

    Creating it would silently hand the user an empty, disposable data root
    inside the container — every wolt they own missing, with no error.
    """
    remedy = (
        f"Mount your wolts directory into the container: "
        f"`docker run -v \"$HOME/.woltspace/wolts:{layout.wolts_dir}\" ...` "
        f"(or point WOLTSPACE_WOLTS_DIR at the mount you use)."
    )
    if not layout.wolts_dir.exists():
        return DoctorCheck(
            "mounts", "fail", f"{layout.wolts_dir} is not mounted", remedy
        )
    if not layout.wolts_dir.is_dir():
        return DoctorCheck(
            "mounts", "fail", f"{layout.wolts_dir} is not a directory", remedy
        )
    if not _really_writable(layout.wolts_dir):
        return DoctorCheck(
            "mounts", "fail", f"{layout.wolts_dir} is mounted read-only", remedy
        )
    return DoctorCheck("mounts", "pass", f"{layout.wolts_dir} is mounted and writable")


def ensure_container_mounts(layout: RuntimeLayout) -> None:
    """Fail fast with the remedy, rather than a traceback deeper in boot."""
    if layout.isolation == "host":
        return
    check = container_mount_check(layout)
    if not check.ok:
        raise MountError(check)


class DataRootConflict(RuntimeError):
    """This process was asked to serve a data root something else is using."""

    def __init__(self, check: "DoctorCheck"):
        self.check = check
        super().__init__(f"{check.detail} {check.remedy}")


ALLOW_SHARED_ENV = "WOLTSPACE_ALLOW_SHARED_DATA_ROOT"

SHARED_REMEDY = (
    "Stop that instance first, use a fresh data root "
    "(`WOLTSPACE_WOLTS_DIR=~/.woltspace/native-wolts woltspace start`), or set "
    f"{ALLOW_SHARED_ENV}=1 if you really mean to share it."
)


CONTROL_PLANE_NEEDLE = "woltspace"
TUNNEL_NEEDLE = "cloudflared"


def _live_tunnel_owner(layout: RuntimeLayout, *, runner=None) -> int | None:
    """A cloudflared this data root is publishing through, right now.

    The pid alone proves nothing: a container reboot recycles pids fast, and a
    stale tunnel.json naming a recycled pid would otherwise look live forever.
    Confirm the process is actually cloudflared before believing the file.
    """
    from .processes import pid_runs_program

    try:
        state = json.loads((layout.platform_state / "tunnel.json").read_text())
    except (FileNotFoundError, json.JSONDecodeError, OSError, TypeError):
        return None
    if not isinstance(state, dict):
        return None
    if state.get("instance_id") and state["instance_id"] == os.environ.get(
        "WOLTSPACE_INSTANCE_ID"
    ):
        return None  # our own tunnel, from this very instance
    pid = state.get("pid")
    if not isinstance(pid, int):
        return None
    kwargs = {"runner": runner} if runner is not None else {}
    # Executable identity, not a word in the argv: `tail -f x-cloudflared.log`
    # is not a tunnel, and our own logs are named exactly that way.
    return pid if pid_runs_program(pid, TUNNEL_NEEDLE, **kwargs) else None


def _running_session_count(layout: RuntimeLayout) -> int:
    """How many sessions this data root believes are alive right now."""
    import sqlite3
    _graft_runtime_lib(layout)
    import lodge_db
    try:
        conn = lodge_db.connect(layout.wolts_dir, readonly=True)
    except sqlite3.Error:  # no lodge.db yet: nothing has run here
        return 0
    try:
        return conn.execute("SELECT count(*) FROM sessions WHERE status='running'").fetchone()[0]
    except sqlite3.Error:
        return 0
    finally:
        conn.close()


def _owner_is_live_and_foreign(layout: RuntimeLayout, *, runner=None) -> "InstanceOwner | None":
    """An owner record that belongs to a control plane still running elsewhere.

    Three ways to be sure it is *not* a live foreigner, and they matter more
    than the ways to be sure it is — a false positive here bricks every restart:

    * it names this very instance;
    * its endpoint answers /health with its own instance id → live, and if that
      id is ours it is us;
    * its pid is dead, or alive but running something else entirely (a reboot
      recycled the number).

    A foreign *hostname* is not by itself proof of life. Container hostnames
    change on every `docker run`, so treating that as a conflict would refuse
    every rebuild on the container's own data root.
    """
    from .instance import read_health, read_owner
    from .processes import pid_argv_has_token

    owner = read_owner(layout)
    if owner is None:
        return None
    if owner.instance_id and owner.instance_id == os.environ.get("WOLTSPACE_INSTANCE_ID"):
        return None

    health = read_health(owner.endpoint or layout.endpoint)
    if health and health.get("instance_id") == owner.instance_id:
        return owner  # it is up and answering: unambiguously live
    if health:
        return None  # something else holds that endpoint; the record is stale

    kwargs = {"runner": runner} if runner is not None else {}
    # A whole argv token, so a path that merely mentions woltspace is not a
    # control plane. Same defect class as the two matchers above.
    if pid_argv_has_token(owner.pid, CONTROL_PLANE_NEEDLE, **kwargs):
        return owner
    return None


def shared_data_root_check(
    layout: RuntimeLayout, *, as_entrypoint: bool = False, runner=None
) -> DoctorCheck | None:
    """Report when this data root is already in use by something else.

    Deliberately *not* scoped to an isolation mode, and — since the review —
    not skipped for entrypoints either. Being the entrypoint means being
    deliberate, not being alone: a second `woltspace start` on another port is
    every bit as deliberate as the first, and across a Docker bind mount the
    flock cannot tell them apart.

    What changes with `as_entrypoint` is which evidence counts. An entrypoint
    is *expected* to find its own leftovers — sessions it will re-adopt, a
    stale owner record from the run it is replacing — so only live, foreign
    evidence stops it. A guest is stopped by anything suggesting use at all.
    """
    if _sharing_allowed():
        return None

    entrypoint = as_entrypoint or layout.is_entrypoint
    severity = "warn" if (layout.isolation == "host" and not entrypoint) else "fail"

    owner = _owner_is_live_and_foreign(layout, runner=runner)
    if owner is not None:
        return DoctorCheck(
            "data-root-sharing",
            severity,
            f"{layout.wolts_dir} is owned by a live control plane "
            f"(pid {owner.pid} on {owner.hostname}, instance {owner.instance_id}, "
            f"serving {owner.endpoint}).",
            SHARED_REMEDY,
        )

    tunnel_pid = _live_tunnel_owner(layout, runner=runner)
    if tunnel_pid:
        return DoctorCheck(
            "data-root-sharing",
            severity,
            f"{layout.wolts_dir} is publishing through a live tunnel "
            f"(cloudflared pid {tunnel_pid}), so a control plane is already using it.",
            SHARED_REMEDY,
        )

    if entrypoint:
        # Running sessions are what an entrypoint exists to re-adopt. They are
        # evidence of a previous run, not of a concurrent one.
        return None

    running = _running_session_count(layout)
    if running:
        return DoctorCheck(
            "data-root-sharing",
            severity,
            f"{layout.wolts_dir} has {running} session(s) marked running, so a "
            f"control plane is already using it.",
            SHARED_REMEDY,
        )
    return None


def _sharing_allowed() -> bool:
    return flag_parse.enabled(os.environ.get(ALLOW_SHARED_ENV))


def ensure_data_root_available(
    layout: RuntimeLayout, *, as_entrypoint: bool = False, runner=None
) -> None:
    """Refuse to serve someone else's live data root. Runs even with --no-doctor.

    This is the guard, not the doctor check: `serve` is normally invoked with
    `--no-doctor`, so a check that only runs inside doctor protects nothing.
    """
    check = shared_data_root_check(layout, as_entrypoint=as_entrypoint, runner=runner)
    if check is not None and check.status == "fail":
        raise DataRootConflict(check)


def _graft_runtime_lib(layout: RuntimeLayout) -> None:
    """Make the install's `container/lib` importable, as `serve` does.

    The harness registry lives there. Without the graft an installed CLI
    (uvx, uv tool) cannot import it, and every harness check falls back to
    names alone: no default-harness validation, no `auth_env` keys.
    """
    lib_dir = str(layout.runtime_lib)
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)


def run_doctor(
    layout: RuntimeLayout, *, check_port: bool = True, as_entrypoint: bool = False
) -> list[DoctorCheck]:
    _graft_runtime_lib(layout)
    checks = []
    version = sys.version_info
    checks.append(DoctorCheck(
        "python",
        "pass" if version >= (3, 11) else "fail",
        f"Python {version.major}.{version.minor}.{version.micro}",
        "Install Python 3.11 or newer." if version < (3, 11) else "",
    ))

    path_python = _path_python_check()
    if path_python is not None:
        checks.append(path_python)
    default_harness = _default_harness_check()
    if default_harness is not None:
        checks.append(default_harness)

    required_assets = (
        layout.install_root / "server",
        layout.install_root / "container" / "lib" / "sessions.py",
        layout.install_root / "public" / "static",
        layout.install_root / "templates" / "tui.html",
        layout.install_root / "templates" / "lodge_off.html",
    )
    missing = [str(path) for path in required_assets if not path.exists()]
    checks.append(DoctorCheck(
        "package",
        "fail" if missing else "pass",
        "runtime and web assets present" if not missing else f"missing: {', '.join(missing)}",
        "Reinstall the woltspace wheel." if missing else "",
    ))

    ancestor = _writable_ancestor(layout.wolts_dir)
    writable = bool(ancestor and ancestor.is_dir() and os.access(ancestor, os.W_OK))
    checks.append(DoctorCheck(
        "data-root",
        "pass" if writable else "fail",
        f"{layout.wolts_dir} (nearest existing parent: {ancestor})",
        f"Create a writable directory or set WOLTSPACE_WOLTS_DIR to one you own." if not writable else "",
    ))

    tmux = shutil.which("tmux")
    checks.append(DoctorCheck(
        "tmux",
        "pass" if tmux else "fail",
        tmux or "not found on PATH",
        "Install tmux and ensure it is on PATH." if not tmux else "",
    ))

    table = _harness_table()
    names = tuple(table) or _FALLBACK_HARNESSES
    harnesses = {name: shutil.which(table.get(name, {}).get("binary", name)) for name in names}
    installed = {name: path for name, path in harnesses.items() if path}
    checks.append(DoctorCheck(
        "harness",
        "pass" if installed else "fail",
        ", ".join(f"{name}={path}" for name, path in installed.items()) or "none found",
        f"Install at least one supported CLI: {', '.join(names)}." if not installed else "",
    ))

    missing_deps = [
        f"{table.get(name, {}).get('label', name)} requires `{req}`"
        for name in installed
        for req in table.get(name, {}).get("requires_binaries", ())
        if not shutil.which(req)
    ]
    if missing_deps:
        checks.append(DoctorCheck(
            "harness-deps",
            "warn",
            "; ".join(missing_deps),
            "Install the missing runtime dependency so the harness TUI can start without prompting.",
        ))

    home = Path.home()
    auth = _auth_paths(home)
    authenticated = [name for name in installed if name in auth and auth[name].is_file()]
    # A harness that authenticates from the lodge environment declares the
    # variables it needs (`auth_env` in its table entry).
    for name in installed:
        if name in authenticated:
            continue
        keys = [key for key in table.get(name, {}).get("auth_env", ()) if os.environ.get(key)]
        if keys:
            note = ""
            if name == "hermes" and keys[0] != "OPENROUTER_API_KEY":
                default_models = table.get("hermes", {}).get("models", {})
                if any(str(m).startswith("openrouter/") for m in default_models.values()):
                    note = "; default tier models use openrouter/"
            authenticated.append(f"{name} ({keys[0]}{note})")
    if "hermes" in installed and not any(a == "hermes" or a.startswith("hermes ") for a in authenticated):
        env_key = _hermes_dotenv_key(home, tuple(table.get("hermes", {}).get("auth_env", ())))
        if env_key:
            authenticated.append(f"hermes (~/.hermes/.env: {env_key})")
    if (
        "claude" in installed
        and "claude" not in authenticated
        and _claude_oauth_account_present(home)
    ):
        authenticated.append("claude (macOS Keychain)")
    # A token in the environment is auth too — Claude Code prefers it over the
    # file. Reporting "no supported auth file detected" at a host that is in
    # fact logged in sends people to re-run a login they do not need. It is
    # named as a token rather than folded in silently: presence is not validity,
    # and someone whose sessions fail while doctor says "pass" needs to know
    # which credential answered before they can remove the dead one.
    if "claude" in installed and "claude" not in authenticated and _claude_token_in_env():
        authenticated.append("claude (env token)")
    checks.append(DoctorCheck(
        "host-auth",
        "pass" if authenticated else "warn",
        ", ".join(authenticated) if authenticated else "no supported auth file detected",
        "Log in with the selected harness; Woltspace will use its existing host auth."
        if not authenticated else "",
    ))

    checks.append(DoctorCheck(
        "browser-terminal",
        "pass" if tmux else "fail",
        "embedded Python PTY bridge" if tmux else "tmux unavailable",
        "Install tmux so browser sessions can attach." if not tmux else "",
    ))

    if layout.isolation != "host":
        checks.append(container_mount_check(layout))

    sharing = shared_data_root_check(layout, as_entrypoint=as_entrypoint)
    if sharing is not None:
        checks.append(sharing)

    from .session_archive import enabled as archive_on
    from .session_archive import keep_days_notice
    if notice := keep_days_notice(layout.wolts_dir):
        checks.append(DoctorCheck("session-archive-setting", "warn", notice))
    if archive_on(layout.wolts_dir):  # advice only: woltspace never writes an engine's settings
        checks.append(DoctorCheck(
            "session-archive", "pass", "sessions.archive is on",
            "Claude Code deletes its transcripts after 30 days unless told: set cleanupPeriodDays high in "
            + ("your own ~/.claude/settings.json" if layout.isolation == "host" else
               "each wolt's own Claude settings (<wolt>/.claude/settings.json)")
            + " so the archive sees them first.",
        ))

    if bad_hosts := _allowed_hosts_check(_raw_allowed_hosts(layout)):
        checks.append(bad_hosts)

    if remote := remote_access_check(layout):
        checks.append(remote)

    if leftovers := _lodge_db_leftovers(layout.wolts_dir):
        checks.append(DoctorCheck(
            "lodge-db-leftovers", "warn", ", ".join(map(str, leftovers)),
            "Left by a crash during a first lodge.db create, or in use by one running now. Stop the "
            "lodge first (every woltspace process that writes lodge.db), then delete them: rm "
            + shlex.join(map(str, leftovers)),
        ))

    if check_port:
        available = _port_available(layout.host, layout.port)
        checks.append(DoctorCheck(
            "port",
            "pass" if available else "fail",
            f"{layout.host}:{layout.port} is {'available' if available else 'already in use'}",
            "Stop the existing service or choose --port <free-port>." if not available else "",
        ))
    return checks


_TAILSCALE_TIMEOUT_S = 3.0
_HOST_LABEL = r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
_ALLOWED_HOST_RE = re.compile(rf"({_HOST_LABEL}(?:\.{_HOST_LABEL})*)\.?(?::([0-9]{{1,5}}))?")


def _raw_allowed_hosts(layout: RuntimeLayout) -> str:
    env_val = os.environ.get("WOLTSPACE_ALLOWED_HOSTS")
    if env_val is not None:
        return env_val
    env_file = layout.wolts_dir / ".env"
    try:
        if not env_file.is_file():
            return ""
        from dotenv import dotenv_values

        return dotenv_values(env_file).get("WOLTSPACE_ALLOWED_HOSTS") or ""
    except (OSError, ImportError, UnicodeDecodeError):
        return ""


def _allowed_hosts_check(raw: str) -> DoctorCheck | None:
    if not raw.strip():
        return None
    bad: list[str] = []
    for token in re.split(r"[,\s]+", raw.strip()):
        if not token:
            continue
        match = _ALLOWED_HOST_RE.fullmatch(token.lower())
        if not match or (match.group(2) and not (1 <= int(match.group(2)) <= 65535)):
            bad.append(token)
    if not bad:
        return None
    return DoctorCheck(
        "allowed-hosts",
        "warn",
        f"ignored malformed WOLTSPACE_ALLOWED_HOSTS entries: {', '.join(bad)}",
        "Fix or remove invalid hostnames in WOLTSPACE_ALLOWED_HOSTS",
    )


def _target_matches_port(target: object, port: int) -> bool:
    if not isinstance(target, str):
        return False
    return bool(re.search(rf"(?:^|//)(?:127\.0\.0\.1|localhost|\[::1\]):{port}(?:$|/)", target.strip().lower()))


def _funnel_targets_lodge(data: dict, addr: str, port: int) -> bool:
    web = data.get("Web")
    if isinstance(web, dict):
        entry = web.get(addr)
        if isinstance(entry, dict) and isinstance(entry.get("Handlers"), dict):
            for handler in entry["Handlers"].values():
                if isinstance(handler, dict) and _target_matches_port(handler.get("Proxy"), port):
                    return True
    tcp = data.get("TCP")
    if isinstance(tcp, dict):
        port_key = addr.rsplit(":", 1)[-1]
        entry = tcp.get(port_key)
        if isinstance(entry, dict) and _target_matches_port(entry.get("TCPForward"), port):
            return True
    return False


def _check_tailscale_funnel(raw_hosts: str, port: int) -> tuple[str, str] | None:
    has_hosts = bool(raw_hosts.strip())
    ts_bin = shutil.which("tailscale")
    if not ts_bin:
        return ("warn", "tailscale CLI not found; could not verify Tailscale Funnel is off") if has_hosts else None
    try:
        res = subprocess.run(
            [ts_bin, "serve", "status", "--json"],
            capture_output=True,
            text=True,
            timeout=_TAILSCALE_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return ("warn", "could not check Tailscale Funnel status (timed out)") if has_hosts else None
    except OSError:
        return ("warn", "could not check Tailscale Funnel status (exec failed)") if has_hosts else None
    if res.returncode != 0:
        return ("warn", "could not check Tailscale Funnel status (tailscale not running or failed)") if has_hosts else None
    try:
        data = json.loads(res.stdout or "{}")
    except ValueError:
        return ("warn", "could not check Tailscale Funnel status (invalid JSON)") if has_hosts else None
    if not isinstance(data, dict):
        return ("warn", "could not check Tailscale Funnel status (unexpected JSON)") if has_hosts else None
    configs = [data]
    fg = data.get("Foreground")
    if isinstance(fg, dict):
        configs.extend(cfg for cfg in fg.values() if isinstance(cfg, dict))
    lodge_funnels: set[str] = set()
    for cfg in configs:
        allow_funnel = cfg.get("AllowFunnel")
        if isinstance(allow_funnel, dict):
            for k, v in allow_funnel.items():
                if v and _funnel_targets_lodge(cfg, str(k), port):
                    lodge_funnels.add(str(k))
    if lodge_funnels:
        return (
            "funnel",
            f"the lodge is public via Tailscale Funnel ({', '.join(sorted(lodge_funnels))}) without Cloudflare Access",
        )
    return ("ok", "")


def remote_access_check(layout: RuntimeLayout) -> DoctorCheck | None:
    import access_settings
    from . import tunnel_flag

    lodge_port = getattr(layout, "port", 7777)
    ts_result = _check_tailscale_funnel(_raw_allowed_hosts(layout), lodge_port)
    if ts_result and ts_result[0] == "funnel":
        return DoctorCheck(
            "remote-access",
            "warn",
            ts_result[1],
            "Run `tailscale funnel status` to see what is public, then turn it off",
        )

    base: DoctorCheck | None = None
    try:
        settings = access_settings.load(access_settings.config_path(layout.wolts_dir))
    except access_settings.AccessInvalid as exc:
        base = DoctorCheck("remote-access", "warn", f"{exc}: remote requests refused",
                           "woltspace access setup, or woltspace access clear")
    else:
        if settings is not None:
            base = DoctorCheck("remote-access", "pass", "remote callers need the owner's Access token "
                               "(a quick tunnel has none, so it lets no one in)")
        else:
            tunnel, _ = tunnel_flag.resolve(os.environ, layout.wolts_dir / ".env", default=layout.isolation != "host")
            if tunnel:
                trial = {"pending": "; a new setting waits for the owner's sign-in",
                         "expired": "; a new setting ran out without the owner's sign-in"}.get(
                             access_settings.status(access_settings.config_path(layout.wolts_dir)), "")
                base = DoctorCheck("remote-access", "warn", f"tunnel on, lodge checks no Access token itself{trial}",
                                   "woltspace access setup, then open the Lodge and sign in")

    if ts_result and ts_result[0] == "warn":
        if base is None:
            return DoctorCheck("remote-access", "warn", ts_result[1], "Check tailscale serve status")
        return DoctorCheck(
            "remote-access",
            "warn",
            f"{base.detail}; {ts_result[1]}",
            base.remedy or "Check tailscale serve status",
        )
    return base


def _lodge_db_leftovers(wolts_dir: Path) -> list[Path]:
    """The private names lodge_db creates a new lodge.db under, left behind when a crash
    came between their create and their unlink (lodge.db, -wal and -shm never match).
    A create running now has one too: nothing here tells the two apart."""
    space = wolts_dir / ".space"
    return [path for path in sorted(space.glob(".lodge.db.*")) if path.is_file() and not path.is_symlink()]


def doctor_ok(checks: list[DoctorCheck]) -> bool:
    return all(check.ok for check in checks)
