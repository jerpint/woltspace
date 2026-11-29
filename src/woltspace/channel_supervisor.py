"""Supervise channel connectors alongside the API, in one control plane.

`woltspace start` gives the connector the same lifecycle as the server: it
starts with the API, stops with it, restarts a bounded number of times if it
dies, and reports its state through `/health` and `woltspace status`.

State is written to `<platform_state>/connectors.json`. That file is a status
report — it never carries a token.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .channels import ConnectorPlan
from .layout import RuntimeLayout
from .processes import pid_alive, process_command

# Bounded restart: at most MAX_RESTARTS crashes inside RESTART_WINDOW seconds.
MAX_RESTARTS = 5
RESTART_WINDOW = 300.0
# A child that dies before it has drawn breath never started at all — a busy
# port, a missing module. The five-minute budget above eventually catches it,
# but slowly and with backoff, so `woltspace status` reads "restarting" for
# minutes while nothing is ever going to change. Consecutive births this short
# end it early, with the plan's remedy instead of another attempt.
FAST_EXIT_SECONDS = 5.0
MAX_FAST_EXITS = 5
BACKOFF_BASE = 1.0
BACKOFF_CAP = 30.0
POLL_INTERVAL = 0.25


def report_path(layout: RuntimeLayout) -> Path:
    return layout.platform_state / "connectors.json"


def read_connector_report(layout: RuntimeLayout) -> dict:
    try:
        report = json.loads(report_path(layout).read_text())
        return report if isinstance(report, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


# A second long-poller on the same bot token makes Telegram reject ours with
# 409 Conflict. Restarting cannot win that race — the other poller owns the
# token until it stops — so we name it instead of looping.
TOKEN_CLASH_MARKERS = (
    "terminated by other getupdates request",
    "conflict: terminated by other",
    "error_code\":409",
    "409 conflict",
)
TOKEN_CLASH_ERROR = (
    "another process is already polling this bot token "
    "(Telegram getUpdates returned 409 Conflict)"
)
TOKEN_CLASH_REMEDY = (
    "One bot token can only be polled by one process. Stop the other instance "
    "(e.g. `woltspace stop`, or stop the container) — or give this instance its "
    "own test bot token in channels.telegram.token."
)
# A child that cannot bind its port will never bind it by trying again: the
# other holder owns it until it stops. The generic fast-exit give-up eventually
# catches this, but only after five stillbirths — and it reports "exited within
# 5s five times", which says nothing about *why*. Name the collision on the
# first death instead.
PORT_CLASH_MARKERS = (
    "eaddrinuse",
    "address already in use",
    "address in use",
)
PORT_CLASH_ERROR = "cannot bind its port — something else already holds it"
LOG_SCAN_LIMIT = 64 * 1024


def find_token_clash(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in TOKEN_CLASH_MARKERS)


def find_port_clash(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in PORT_CLASH_MARKERS)


def _contains_tokens(argv: list[str], signature: list[str]) -> bool:
    """Whether `signature` appears as an adjacent run of tokens in `argv`."""
    if not signature or len(signature) > len(argv):
        return False
    span = len(signature)
    return any(
        argv[index:index + span] == signature
        for index in range(len(argv) - span + 1)
    )


def _matches_connector(pid: int, record: dict, *, ps_bin="ps", runner=subprocess.run) -> bool:
    """Only reap a pid still running the exact connector we recorded.

    Structural, and fails closed. Two earlier versions of this were substring
    tests and both were wrong: `command[-1]` is "bot/" in the dev-reload form,
    and the module name occurs in any file *named* after it — `tail -f
    bot.telegram_adapter.log` matched. The signature is an adjacent token pair,
    `-m <module>`, which a path cannot forge. No signature, no match, no
    signal: a record written before this field existed reaps nothing.
    """
    signature = [str(part) for part in (record.get("process_signature") or [])]
    if not signature:
        return False
    running = process_command(pid, ps_bin=ps_bin, runner=runner)
    if not running:
        return False
    return _contains_tokens(running.split(), signature)


def timeout_for_stillborn() -> float:
    """A child that must die immediately after birth gets a short leash."""
    return 5.0


def backoff_delay(restarts: int) -> float:
    return min(BACKOFF_BASE * (2 ** max(restarts - 1, 0)), BACKOFF_CAP)


@dataclass
class ConnectorState:
    plan: ConnectorPlan
    state: str = "pending"
    pid: int | None = None
    restarts: int = 0
    started_at: float = 0.0
    last_exit_code: int | None = None
    error: str = ""
    log: str = ""
    remedy_override: str = ""
    token_clash: bool = False
    port_clash: bool = False
    log_offset: int = 0
    crash_times: list[float] = field(default_factory=list)
    fast_exits: int = 0
    # Bumped by each owner restart: a watcher that waited out a backoff
    # meanwhile must not launch a second copy.
    incarnation: int = 0

    def to_record(self) -> dict:
        record = self.plan.to_record()
        if self.remedy_override:
            record["remedy"] = self.remedy_override
        record.update({
            "state": self.state,
            "pid": self.pid,
            "restarts": self.restarts,
            "started_at": int(self.started_at) or None,
            "last_exit_code": self.last_exit_code,
            "error": self.error or None,
            "log": self.log or None,
        })
        return record


# What an isolated connector inherits from the control plane: how to run a
# process, find certificates and reach the network. Never a secret.
CHILD_ENV_ALLOWLIST = (
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "LC_ALL",
    "LC_CTYPE", "TZ", "TMPDIR", "TERM", "SYSTEMROOT", "PYTHONIOENCODING",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
)


def child_environment(plan, parent=None) -> dict:
    """The environment a connector's process starts with.

    A built-in connector with its own class inherits the control plane's
    environment, as it always has. A declared connector (`isolated_env`) gets
    the allowlist above plus its plan's own env: only its declared secrets.
    """
    parent = os.environ if parent is None else parent
    if getattr(plan, "isolated_env", False):
        env = {key: parent[key] for key in CHILD_ENV_ALLOWLIST if key in parent}
    else:
        env = dict(parent)
    env.update(plan.env)
    return env


def _connector_token(layout: RuntimeLayout, plan) -> str:
    from .channels import _registry

    _registry(layout)  # puts the runtime library on sys.path
    import connector_broker

    return connector_broker.new_token(Path(plan.socket_dir), plan.name)


def publish_socket_connectors(layout: RuntimeLayout, plans) -> None:
    """Tell the lodge's server which folder connectors to serve, and their owners."""
    from .channels import _registry

    _registry(layout)
    import connector_host

    connector_host.write_lodge_file(layout.wolts_dir, [
        {"name": plan.name, "owners": list(plan.owners)}
        for plan in plans if plan.enabled and plan.socket_dir
    ])


# The supervisor this control plane runs, so the lodge API can restart one
# connector without restarting the lodge. None when this process runs none
# (a reloading dev server serves the API from a child process).
_ACTIVE: "ChannelSupervisor | None" = None


def active_supervisor() -> "ChannelSupervisor | None":
    return _ACTIVE


class ChannelSupervisor:
    """Start, watch, bounded-restart, and stop connector child processes."""

    def __init__(
        self,
        layout: RuntimeLayout,
        plans: list[ConnectorPlan],
        *,
        max_restarts: int = MAX_RESTARTS,
        restart_window: float = RESTART_WINDOW,
        fast_exit_seconds: float = FAST_EXIT_SECONDS,
        max_fast_exits: int = MAX_FAST_EXITS,
        poll_interval: float = POLL_INTERVAL,
        popen=subprocess.Popen,
        sleep=time.sleep,
        clock=time.time,
        ps_bin: str | None = None,
        runner=subprocess.run,
        already_reaped: bool = False,
    ):
        self.layout = layout
        self._already_reaped = already_reaped
        self.ps_bin = ps_bin or os.environ.get("WOLTSPACE_PS_BIN", "ps")
        self._run = runner
        self.max_restarts = max_restarts
        self.restart_window = restart_window
        self.fast_exit_seconds = fast_exit_seconds
        self.max_fast_exits = max_fast_exits
        self.poll_interval = poll_interval
        self._popen = popen
        self._sleep = sleep
        self._clock = clock
        self.states = {plan.name: ConnectorState(plan) for plan in plans}
        self._children: dict[str, subprocess.Popen] = {}
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        # Every launch decision — an owner restart, or the watcher's crash
        # restart — holds this, so two launches of one connector never overlap.
        self._launch_lock = threading.RLock()
        # Publishing writes one temporary file; two threads must not share it.
        self._publish_lock = threading.Lock()

    # -- lifecycle ---------------------------------------------------------

    def reap_orphans(self) -> list[int]:
        """Kill connectors a previous control plane left behind.

        A `kill -9`, an OOM, or a `docker kill` never reaches `stop()`, and the
        connector runs in its own process group, so it survives — still holding
        the bot token. The next start would then spawn a rival that loses the
        409 race and reports a remedy (`woltspace stop`) which cannot help,
        because nothing tracks the orphan. `connectors.json` does: it already
        records the pid and the command.
        """
        reaped = []
        for record in read_connector_report(self.layout).get("connectors", []):
            pid = record.get("pid")
            if not isinstance(pid, int) or pid <= 0 or not pid_alive(pid):
                continue
            if not _matches_connector(
                pid, record, ps_bin=self.ps_bin, runner=self._run
            ):
                continue
            try:
                os.killpg(os.getpgid(pid), signal.SIGTERM)
            except (ProcessLookupError, PermissionError, OSError):
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    continue
            reaped.append(pid)
        for _ in range(40):
            if not any(pid_alive(pid) for pid in reaped):
                break
            time.sleep(0.05)
        for pid in reaped:
            if pid_alive(pid):
                try:
                    os.killpg(os.getpgid(pid), signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    pass
            try:
                # If the orphan happens to be our own child (a restart inside
                # one process), collect it rather than leave a zombie holding
                # the pid.
                os.waitpid(pid, os.WNOHANG)
            except (ChildProcessError, OSError):
                pass
        return reaped

    def start(self, *, watch: bool = True) -> None:
        """Spawn every enabled connector. `watch=False` leaves ticking to the caller."""
        global _ACTIVE
        _ACTIVE = self
        self.layout.logs_dir.mkdir(parents=True, exist_ok=True)
        if not self._already_reaped:
            orphans = self.reap_orphans()
            if orphans:
                print(f"[connectors] reaped {len(orphans)} orphaned connector(s): {orphans}")
        for name, state in self.states.items():
            if not state.plan.enabled:
                state.state = "disabled"
                continue
            self._spawn(name)
        self.publish()
        if watch and any(state.plan.enabled for state in self.states.values()):
            self._thread = threading.Thread(
                target=self._watch, name="channel-supervisor", daemon=True
            )
            self._thread.start()

    def stop(self, *, timeout: float = 10.0) -> None:
        global _ACTIVE
        if _ACTIVE is self:
            _ACTIVE = None
        self._stopping.set()
        # Snapshot and mark under one lock hold, so a _spawn racing this can
        # only ever land on the stillborn branch — never re-publish `running`.
        with self._lock:
            children = list(self._children.items())
            self._children.clear()
            # Every state that is not deliberately disabled ends stopped —
            # including one still "pending" because its spawn had not finished.
            # Otherwise memory says stopped while connectors.json says pending.
            for name, state in self.states.items():
                if state.state != "disabled":
                    state.state = "stopped"
                    state.pid = None
        for _name, child in children:
            self._terminate(child, timeout=timeout)
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        self._thread = None
        self.publish()

    def restart(self, name: str, *, timeout: float = 10.0) -> dict:
        """Stop one connector and start it again, on the owner's word.

        The new process runs the program on disk now, so a fixed connector
        takes effect without restarting the lodge. Its command, environment
        and secrets are the plan made at boot: a config.json change to them
        is a new plan, and that is a lodge restart. A connector that gave up after
        crashing gets a clean slate: its crash count and flags start over.
        Turning a connector on or off still takes a lodge restart: that is a
        new plan, not a new process.
        """
        state = self.states.get(name)
        if state is None:
            raise KeyError(name)
        if not state.plan.enabled:
            raise ValueError(f"{name} is turned off; turning it on takes a lodge restart")
        with self._launch_lock:
            if self._stopping.is_set():
                raise RuntimeError("the lodge is stopping")
            with self._lock:
                # Out of the table first: the watcher then neither counts this
                # exit as a crash nor starts a second copy.
                child = self._children.pop(name, None)
                state.incarnation += 1
                state.state = "restarting"
                state.error = "restarting on request"
                state.pid = None
            if child is not None:
                self._terminate(child, timeout=timeout)
                state.last_exit_code = child.poll()
            state.crash_times = []
            state.fast_exits = 0
            state.token_clash = False
            state.remedy_override = ""
            self._spawn(name)
        self.publish()
        return state.to_record()

    # -- internals ---------------------------------------------------------

    def _log_path(self, name: str) -> Path:
        return self.layout.logs_dir / f"connector-{name}.log"

    def _spawn(self, name: str) -> None:
        state = self.states[name]
        plan = state.plan
        log_path = self._log_path(name)
        state.log = str(log_path)
        env = child_environment(plan)
        if plan.socket_dir:
            # A fresh token for every launch: a process left from an earlier
            # one is turned away by the lodge's socket.
            env["WOLTSPACE_CONNECTOR_TOKEN"] = _connector_token(self.layout, plan)
        try:
            handle = log_path.open("a")
            # The adapter may log a request URL, and a request URL carries the
            # token. Keep it as private as the report beside it.
            os.chmod(log_path, 0o600)
            # Scan only what *this* life writes. The log is appended across
            # restarts and across the container/native boundary, so a 409 from
            # a previous instance — the container's, weeks ago — would
            # otherwise degrade a perfectly healthy fresh connector on its
            # first tick.
            state.log_offset = handle.tell()
            # The flag describes *this* incarnation's log and nothing else. A
            # marker seen in a previous life — or a connector that merely
            # relayed a message containing the phrase — must not follow the
            # child across a restart and condemn it forever.
            state.port_clash = False
        except OSError as exc:
            state.state = "failed"
            state.error = f"cannot open {log_path}: {exc}"
            return
        try:
            child = self._popen(
                list(plan.command),
                cwd=plan.cwd or None,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                close_fds=True,
            )
        except OSError as exc:
            handle.close()
            state.state = "failed"
            state.error = str(exc)
            return
        finally:
            if not handle.closed:
                handle.close()
        # Registration and the state transition must be one atomic step. If
        # `running` were published after releasing the lock, a stop() that
        # interleaved would terminate this child, mark it stopped, and then be
        # overwritten back to `running` — a dead pid reported as healthy.
        with self._lock:
            if self._stopping.is_set():
                # stop() already took its snapshot; this child would never be
                # in it. Drop it here rather than leak a poller that `stop`
                # has already reported as stopped.
                stillborn = True
            else:
                self._children[name] = child
                state.pid = child.pid
                state.state = "running"
                state.error = ""
                state.started_at = self._clock()
                stillborn = False
        if stillborn:
            self._terminate(child, timeout=timeout_for_stillborn())
            with self._lock:
                state.pid = None
                state.state = "stopped"

    def _terminate(self, child: subprocess.Popen, *, timeout: float) -> None:
        if child.poll() is not None:
            return
        try:
            os.killpg(os.getpgid(child.pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                child.terminate()
            except OSError:
                return
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if child.poll() is not None:
                return
            time.sleep(0.05)
        try:
            os.killpg(os.getpgid(child.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                child.kill()
            except OSError:
                pass

    def _watch(self) -> None:
        while not self._stopping.is_set():
            self.poll_once()
            self._sleep(self.poll_interval)

    def scan_log(self, name: str) -> bool:
        """Read what the connector appended since last tick; report a token clash.

        A clashing connector stays alive but deaf — python-telegram-bot logs the
        409 and keeps retrying — so a liveness check alone would call it healthy.
        """
        state = self.states[name]
        if not state.log:
            return False
        try:
            size = os.path.getsize(state.log)
            if size < state.log_offset:
                # Truncated or rotated. Without this, seek() lands past EOF and
                # clash detection goes permanently blind.
                state.log_offset = 0
            with open(state.log, "r", errors="replace") as handle:
                handle.seek(state.log_offset)
                chunk = handle.read(LOG_SCAN_LIMIT)
                state.log_offset = handle.tell()
        except OSError:
            return False
        if not chunk:
            return False
        # Noted, not acted on: a child that logged this is already dying, and
        # the exit path is where a refusal to restart belongs. Recorded here
        # because the offset only passes over each line once.
        if find_port_clash(chunk):
            state.port_clash = True
        if not find_token_clash(chunk):
            return False
        state.state = "degraded"
        state.error = TOKEN_CLASH_ERROR
        state.remedy_override = TOKEN_CLASH_REMEDY
        state.token_clash = True
        return True

    def last_log_line(self, name: str) -> str:
        """The child's parting words, for a status line that names the cause."""
        state = self.states[name]
        if not state.log:
            return ""
        try:
            with open(state.log, "r", errors="replace") as handle:
                handle.seek(max(os.path.getsize(state.log) - LOG_SCAN_LIMIT, 0))
                lines = [line.strip() for line in handle.read().splitlines() if line.strip()]
        except OSError:
            return ""
        return lines[-1][:200] if lines else ""

    def poll_once(self) -> None:
        """One supervision tick. Public so tests can drive it deterministically."""
        changed = False
        for name, state in self.states.items():
            if not state.plan.enabled or state.state in {"failed", "stopped", "disabled"}:
                continue
            if state.state in {"running", "degraded"}:
                # Under the launch lock: an owner restart clears a clash, and a
                # scan of the old child's log must not land on the new child.
                with self._launch_lock:
                    if self.scan_log(name):
                        changed = True
            with self._lock:
                child = self._children.get(name)
            if child is None:
                continue
            code = child.poll()
            if code is None:
                continue
            # Deciding what this exit means, and any launch, happen under the
            # launch lock: an owner restart either finished before (the child
            # is no longer ours to judge) or waits until this is settled.
            with self._launch_lock:
                delay = self._after_exit(name, state, child, code)
                incarnation = state.incarnation
            changed = True
            if delay is None:
                continue
            self.publish()
            self._sleep(delay)
            with self._launch_lock:
                if self._stopping.is_set():
                    state.state = "stopped"
                    continue
                if state.incarnation != incarnation or name in self._children:
                    continue  # an owner restart started it during the wait
                self._spawn(name)
        if changed:
            self.publish()

    def _after_exit(self, name: str, state: ConnectorState, child, code: int) -> float | None:
        """Record one connector's exit. The backoff before restarting it, or None for no restart."""
        with self._lock:
            if self._children.get(name) is not child:
                return None  # an owner restart took it over; not a crash
            self._children.pop(name, None)
        state.last_exit_code = code
        state.pid = None
        if self._stopping.is_set():
            state.state = "stopped"
            return None
        self.scan_log(name)
        if state.token_clash:
            # It did not merely die; it died because another poller owns the
            # token. Restarting would lose the same race five more times.
            state.state = "failed"
            state.error = TOKEN_CLASH_ERROR
            return None
        # Wall clock, not monotonic: the window means "crashes per five
        # minutes", and on macOS time.monotonic() does not advance while
        # the machine is asleep — a suspend would otherwise look like no
        # time passing at all.
        now = self._clock()
        died_fast = now - state.started_at < self.fast_exit_seconds
        if state.port_clash and died_fast:
            # It died on the socket, not on its work. Five more attempts
            # would collide five more times; the plan's remedy already
            # names the port and the knob that moves it.
            #
            # Only on a *fast* exit. A connector that ran happily for an
            # hour did not fail to bind — whatever put the phrase in its
            # log, it was not this death, and it deserves the ordinary
            # restart every other crash gets.
            tail = self.last_log_line(name)
            state.state = "failed"
            state.error = (
                f"{PORT_CLASH_ERROR} (exit code {code}); not restarting"
                + (f": {tail}" if tail else "")
            )
            return None
        if died_fast:
            state.fast_exits += 1
        else:
            state.fast_exits = 0
        if state.fast_exits >= self.max_fast_exits:
            tail = self.last_log_line(name)
            state.state = "failed"
            state.error = (
                f"exited within {self.fast_exit_seconds:g}s of starting "
                f"{state.fast_exits} times in a row (last code {code}); not restarting"
                + (f": {tail}" if tail else "")
            )
            return None
        state.crash_times = [
            stamp for stamp in state.crash_times if now - stamp < self.restart_window
        ]
        state.crash_times.append(now)
        if len(state.crash_times) > self.max_restarts:
            state.state = "failed"
            state.error = (
                f"exited {len(state.crash_times)} times within "
                f"{self.restart_window:g}s (last code {code}); not restarting"
            )
            return None
        state.restarts += 1
        delay = backoff_delay(state.restarts)
        state.state = "restarting"
        state.error = f"exited with {code}; restarting in {delay:g}s"
        return delay

    # -- reporting ---------------------------------------------------------

    def report(self) -> dict:
        return {
            "connectors": [state.to_record() for state in self.states.values()],
            "updated": int(time.time()),
        }

    def publish(self) -> None:
        # The watcher and an owner restart (an API thread) both publish: one
        # at a time, or one replaces the shared temporary file under the other.
        with self._publish_lock:
            path = report_path(self.layout)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.report(), indent=2) + "\n")
            tmp.chmod(0o600)
            tmp.replace(path)
