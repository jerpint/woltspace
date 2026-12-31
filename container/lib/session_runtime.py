"""Registry-backed process control for named Woltspace sessions.

Woltspace session records are the durable authority.  Tmux is an implementation
detail beneath them: new sessions persist an exact tmux session and pane handle,
and later operations use that handle rather than discovering agent processes or
guessing among panes.

Two questions are asked of a session, and they are deliberately different:

* **Is it alive?** — a session-level question.  A record is live while its tmux
  session exists at all, which is what `list()`, `reconcile()` and the stop
  paths have always meant by it.  Answering this pane-strictly would strand a
  session whose persisted pane went away: too dead to message, too alive to
  reap.
* **Where do I deliver?** — a pane-level question, and the reason handles are
  persisted at all.  `resolve_delivery_pane` answers it, and agent detection
  walks the same pane set, so a session is never found in one pane and pasted
  into another.
"""

from __future__ import annotations

import os
import re
import shlex
import signal
import subprocess
import termios
import threading
import time
from dataclasses import asdict, dataclass
from typing import Callable, Iterable, Protocol, runtime_checkable

import proc_identity
from env_compat import export_both
from runtime_context import RuntimeContext


_TMUX_TIMEOUT = 10
# stop()'s sweep of a session's leftover processes: one total budget, its own ps
# timeout, and the waits before SIGTERM and SIGKILL. Polled, never slept whole.
_SWEEP_BUDGET, _SWEEP_PS_TIMEOUT, _SWEEP_STEP = 5.0, 2.0, 0.05
_SWEEP_TERM_AFTER, _SWEEP_KILL_AFTER = 0.5, 2.0

# The batched liveness check (`sessions_with_process`, behind every session
# list) shares one process snapshot for this long. A lodge with a thousand
# sessions answers a burst of list requests with one `ps` instead of one each,
# and callers that arrive while a snapshot is being taken wait for it rather
# than starting their own. See TmuxSessionRuntime._shared_process_table.
PROCESS_SNAPSHOT_MAX_AGE = 1.0
_snapshot_lock = threading.Lock()
_snapshot: tuple | None = None  # (key, taken_at, table)
_SAFE_BUFFER = re.compile(r"[^A-Za-z0-9_-]")
_SESSION_ENV_KEYS = (
    "HOME",
    "PATH",
    "CODEX_HOME",
    "CLAUDE_CONFIG_DIR",
    "OPENCODE_CONFIG_DIR",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "XDG_CACHE_HOME",
    # Both spellings of every renamed variable travel to the session. The
    # platform reads the WOLTSPACE_* names; skills and tools written against
    # the old ones keep working until 1.0. See docs/environment.md.
    "WOLTSPACE_WOLTS_DIR",
    "WOLTS_DIR",
    "WOLTSPACE_WOLT_DIR",
    "WOLT_DIR",
    "WOLTSPACE_WOLT_NAME",
    "WOLT_NAME",
    "WOLTSPACE_WOLT_SESSION",
    "WOLT_SESSION",
    "WOLTSPACE_DIR",
    "WOLTSPACE_ISOLATION",
    # Which control plane this session belongs to. A session that reaches its
    # lodge — `notify`, `push-view`, `woltspace session send` — dials
    # WOLTSPACE_API, and tmux hands panes the *server's*
    # environment, which on a pre-existing tmux server may name a different
    # instance entirely. Carrying it explicitly is what makes a second
    # instance (`woltspace start --port 8080`) talk to itself.
    "WOLTSPACE_API",
    "WOLTSPACE_PYTHON",
    "WOLTSPACE_HOST",
    "WOLTSPACE_PORT",
    "WOLTSPACE_TMUX_BIN",
    "WOLTSPACE_PS_BIN",
)


def _comm_name(raw: str) -> str:
    """Normalize one ps `comm` field to a bare executable name.

    Harness process names are bare ("claude", "codex", "run-session.sh"), but
    what `comm` reports is not: GNU ps gives the bare name, BSD ps (macOS
    native) gives whatever argv[0] held — often an absolute path
    (/usr/local/bin/claude), and a login shell reports itself as "-zsh". A
    literal comparison against the raw field silently misses those, and a miss
    reads as "no agent here".
    """
    name = raw.strip()
    if name.startswith("-"):
        name = name[1:]
    return name.rsplit("/", 1)[-1]


# comm names that mean "this process is an interpreter, and what it is really
# running is named on its command line". A shebang script never shows up under
# its own name in `comm` on either ps: `#!/usr/bin/env bash run-session.sh` is
# reported as `bash`.
_INTERPRETER_NAMES = frozenset({
    "sh", "bash", "zsh", "dash", "ksh", "ash", "env",
    "python", "python3", "perl", "ruby", "node", "uv",
})


def _script_name(comm: str, raw_args: str) -> str:
    """The basename of the script an interpreter process was handed, or "".

    Only interpreters get one: for anything else `comm` is already the answer
    and reading argv would just rename it after its first argument.  Options
    are skipped, and a `-c` shell is running inline text rather than a file,
    so it has no script name at all.
    """
    if comm not in _INTERPRETER_NAMES:
        return ""
    tokens = raw_args.split()
    for token in tokens[1:]:
        if token in ("-c", "--command"):
            return ""
        if token.startswith("-"):
            continue
        if comm == "env" and "=" in token:
            # `env WOLTS_DIR=… PATH=… run-session.sh` — the assignments come
            # before the program env is about to exec.
            continue
        return token.rsplit("/", 1)[-1]
    return ""


def _session_env_value(key: str, value: str) -> str:
    """Adjust one carried variable for the session that will inherit it.

    Only PATH is adjusted: sessions call `notify`, `push-view` and friends by
    bare name, and natively-spawned ones inherit a control-plane PATH that has
    never heard of `<install_root>/container/bin`. The container image already
    ships that directory on PATH, and some hosts export it by hand, so the
    prepend is skipped when it is already a component — copies must not stack.
    """
    if key != "PATH":
        return value
    install_root = os.environ.get("WOLTSPACE_DIR")
    if not install_root:
        return value
    bin_dir = os.path.join(install_root, "container", "bin")
    if not os.path.isdir(bin_dir) or bin_dir in value.split(os.pathsep):
        return value
    return f"{bin_dir}{os.pathsep}{value}"


def tty_is_raw(path: str) -> bool | None:
    """Whether the terminal at `path` is in raw mode, or None if unreadable.

    A pane's terminal is cooked (ICANON set) until the program in it takes it
    raw. Ink (Claude Code), codex, opencode, hermes and pi all clear ICANON,
    with ECHO and ISIG, early in boot and keep it cleared for the app's life,
    turns included. Raw is not readiness: Claude Code goes raw about 0.05 s
    after exec and still drops pasted input for the better part of a second
    after that, so readiness is the agent's age (sessions.AGENT_INPUT_READY_AGE)
    and the mode is only reported. A shell at a readline prompt is raw too:
    this says nothing about *what* is in the pane.

    Opened read-only, non-blocking and without becoming our controlling
    terminal; reading the attributes changes nothing for the program using it.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY)
    except OSError:
        return None
    try:
        lflag = termios.tcgetattr(fd)[3]
    except termios.error:
        return None
    finally:
        os.close(fd)
    return not (lflag & termios.ICANON)


def _etime_seconds(raw: str) -> int | None:
    """Seconds since a process started, from one ps `etime` field, or None.

    `etime` is `[[dd-]hh:]mm:ss` on GNU and BSD ps alike; `etimes`, plain
    seconds, would be simpler but is GNU-only. A bare `ss` is taken too.
    """
    days, dash, clock = raw.strip().rpartition("-")
    parts = clock.split(":")
    fields = parts + ([days] if dash else [])
    if len(parts) > 3 or not all(f.isascii() and f.isdigit() for f in fields):
        return None
    seconds = 0
    for part in parts:
        seconds = seconds * 60 + int(part)
    return (int(days) if dash else 0) * 86400 + seconds


class TmuxLaunchError(subprocess.CalledProcessError):
    """A tmux launch command failed; str(self) leads with tmux's stderr, never the command."""

    def __init__(self, returncode: int, cmd, output=None, stderr=None, *, action: str = "tmux"):
        super().__init__(returncode, cmd, output=output, stderr=stderr)
        self.action = action

    def __str__(self) -> str:
        detail = (self.stderr or self.output or "").strip()
        if detail:
            return f"{detail} ({self.action} exited {self.returncode})"
        return f"{self.action} exited {self.returncode}"


@dataclass(frozen=True)
class RuntimeHandle:
    """Exact process-runtime address stored beneath a Woltspace session ID."""

    woltspace_session_id: str
    tmux_session_name: str
    pane_id: str = ""
    kind: str = "tmux"

    def to_record(self) -> dict:
        return asdict(self)

    def at_pane(self, pane_id: str) -> "RuntimeHandle":
        """Same session, addressed at a specific pane."""
        return RuntimeHandle(
            woltspace_session_id=self.woltspace_session_id,
            tmux_session_name=self.tmux_session_name,
            pane_id=pane_id,
            kind=self.kind,
        )

    @classmethod
    def from_record(cls, session: dict) -> "RuntimeHandle":
        runtime = session.get("runtime") or {}
        session_id = session.get("name", "")
        return cls(
            woltspace_session_id=runtime.get("woltspace_session_id") or session_id,
            tmux_session_name=runtime.get("tmux_session_name") or session_id,
            pane_id=runtime.get("pane_id") or "",
            kind=runtime.get("kind") or "tmux",
        )


@dataclass(frozen=True)
class TmuxPane:
    session_name: str
    pane_id: str
    pane_pid: str
    active: bool


@runtime_checkable
class SessionRuntime(Protocol):
    """Process-control boundary beneath Woltspace's named session registry."""

    def spawn(self, session_id: str, cwd: str, command: str) -> RuntimeHandle: ...
    def spawn_in_session(
        self, handle: RuntimeHandle, cwd: str, command: str
    ) -> RuntimeHandle: ...
    def is_alive(self, handle: RuntimeHandle) -> bool: ...
    def handle_is_alive(self, handle: RuntimeHandle) -> bool: ...
    def paste(self, handle: RuntimeHandle, text: str, settle: float = 0.0) -> None: ...
    def capture(self, handle: RuntimeHandle, start: str | None = "-30") -> str: ...
    def input_ready(self, handle: RuntimeHandle) -> bool | None: ...
    def agent_age(
        self, handle: RuntimeHandle, process_names: Iterable[str]
    ) -> int | None: ...
    def last_keys(self, timeout: float | None = None) -> dict[str, int]: ...
    def stop(self, handle: RuntimeHandle) -> bool: ...
    def list_session_names(self, include_main: bool = False) -> set[str]: ...
    def has_descendant_process(
        self, handle: RuntimeHandle, process_names: Iterable[str]
    ) -> bool | None: ...
    def resolve_process_handle(
        self, handle: RuntimeHandle, process_names: Iterable[str]
    ) -> RuntimeHandle | None: ...
    def sessions_with_process(
        self, process_names: Iterable[str]
    ) -> set[str] | None: ...


class TmuxSessionRuntime:
    """Tmux implementation using exact handles created for named sessions."""

    def __init__(
        self,
        context: RuntimeContext | None = None,
        *,
        runner: Callable | None = None,
        sleeper: Callable[[float], None] | None = None,
    ):
        self.context = context or RuntimeContext.from_env()
        self._runner = runner
        self._sleeper = sleeper

    # Late-bound on purpose: with no explicit runner injected, every call looks
    # subprocess.run up fresh, so a test that patches the subprocess module is
    # still honored by a runtime built before the patch.
    @property
    def _run(self) -> Callable:
        return self._runner if self._runner is not None else subprocess.run

    @property
    def _sleep(self) -> Callable[[float], None]:
        return self._sleeper if self._sleeper is not None else time.sleep

    @property
    def tmux(self) -> str:
        return self.context.tmux_bin

    # -- pane inventory ----------------------------------------------------

    def panes_for_session(self, session_name: str) -> list[TmuxPane]:
        """List every pane in one exact named session, across all its windows."""
        try:
            result = self._run(
                [
                    self.tmux,
                    "list-panes",
                    "-s",
                    "-t",
                    f"={session_name}",
                    "-F",
                    "#{session_name}\t#{pane_id}\t#{pane_pid}\t#{pane_active}",
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=_TMUX_TIMEOUT,
            )
        except (subprocess.SubprocessError, OSError):
            return []
        return self._parse_panes(result.stdout if isinstance(result.stdout, str) else "")

    def all_panes(self) -> list[TmuxPane]:
        """List panes across the tmux server for reconciliation and cleanup."""
        try:
            result = self._run(
                [
                    self.tmux,
                    "list-panes",
                    "-a",
                    "-F",
                    "#{session_name}\t#{pane_id}\t#{pane_pid}\t#{pane_active}",
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=_TMUX_TIMEOUT,
            )
        except (subprocess.SubprocessError, OSError):
            return []
        return self._parse_panes(result.stdout if isinstance(result.stdout, str) else "")

    @staticmethod
    def _parse_panes(raw: str) -> list[TmuxPane]:
        panes = []
        for line in raw.splitlines():
            parts = line.split("\t")
            if len(parts) != 4 or not parts[0] or not parts[1]:
                continue
            panes.append(
                TmuxPane(
                    session_name=parts[0],
                    pane_id=parts[1],
                    pane_pid=parts[2],
                    active=parts[3] == "1",
                )
            )
        return panes

    def list_session_names(self, include_main: bool = False) -> set[str]:
        names = {pane.session_name for pane in self.all_panes()}
        if not include_main:
            names.discard("main")
        return names

    # -- liveness ----------------------------------------------------------

    def is_alive(self, handle: RuntimeHandle) -> bool:
        """Whether the session exists at all — the one liveness definition.

        Deliberately session-level, not pane-level.  `list()`, `reconcile()`
        and the stop paths have always meant "tmux still has this session",
        and a stale persisted pane must not make a running session look dead:
        the stop paths would then skip the kill and leave it running forever,
        while the vulture would refuse to reap it.  Pane identity governs
        delivery (`resolve_delivery_pane`), not existence.
        """
        return bool(self.panes_for_session(handle.tmux_session_name))

    def session_exists(self, handle: RuntimeHandle) -> bool | None:
        """Like is_alive, but only a tmux that answered says False (no such session, or
        no server): a timeout or a missing binary is None, unknown."""
        try:
            self._run([self.tmux, "has-session", "-t", f"={handle.tmux_session_name}"],
                      capture_output=True, text=True, check=True, timeout=_TMUX_TIMEOUT)
        except subprocess.CalledProcessError:
            return False
        except (subprocess.SubprocessError, OSError):
            return None
        return True

    def handle_is_alive(self, handle: RuntimeHandle) -> bool:
        """Whether this handle's exact persisted execution surface exists."""
        if not handle.pane_id:
            return False
        return any(
            pane.pane_id == handle.pane_id
            for pane in self.panes_for_session(handle.tmux_session_name)
        )

    # -- pane resolution ---------------------------------------------------

    def resolve_delivery_pane(
        self,
        handle: RuntimeHandle,
        process_names: Iterable[str] | None = None,
    ) -> RuntimeHandle:
        """Resolve the exact pane to talk to for this session.

        Records written before runtime handles carry no pane_id — that is
        every session already on disk — and a persisted pane can also go away
        beneath a live session.  Both fall back to inspecting the session's
        panes rather than addressing it by bare name, because tmux resolves a
        bare name to the *active* pane of the *current* window: with the human
        looking at a second window, a paste meant for the agent lands in
        whatever they last clicked on.

        A handle that already names a pane is used as-is.  Callers get one
        either from the record written at spawn or from `resolve_agent_handle`,
        which just walked the panes to find the agent; re-verifying it here
        would cost a second tmux call and could only lose information.  If such
        a pane has since died, tmux says so loudly on the paste — far better
        than silently retargeting the message at some other pane.

        With no pane to go on: the only pane when there is just one, else the
        pane whose process tree actually carries the agent — the same walk
        `has_descendant_process` uses, so detection and delivery can never
        disagree.  Failing that, the bare session name, and tmux picks as it
        always did.
        """
        if handle.pane_id:
            return handle

        panes = self.panes_for_session(handle.tmux_session_name)
        if not panes:
            # Nothing to resolve. Address the bare name so a dead session
            # fails exactly as it did pre-refactor.
            return self._bare(handle)
        if len(panes) == 1:
            return handle.at_pane(panes[0].pane_id)
        if process_names:
            matched = self._panes_running(panes, process_names)
            if matched:
                return handle.at_pane(matched[0].pane_id)
        return self._bare(handle)

    @staticmethod
    def _bare(handle: RuntimeHandle) -> RuntimeHandle:
        """Address the session by bare name — tmux's own active-pane pick.

        The '=' exact-match prefix is deliberately absent: tmux honors it for a
        target-session (has-session, kill-session) but rejects it for a
        target-pane (paste-buffer, capture-pane, send-keys) with
        "can't find pane: =<name>".
        """
        return handle.at_pane(handle.tmux_session_name)

    # -- process control ---------------------------------------------------

    @staticmethod
    def _launch_command(command: str) -> str:
        """Carry path/auth locations across a pre-existing tmux server.

        Tmux panes inherit the server environment, which may predate the
        current Woltspace install or data root. Prefix only non-secret path and
        runtime variables; harness tokens are intentionally never embedded in
        a visible tmux start command.
        """
        # `export_both` fills in the other spelling of every renamed
        # variable, so a session inherits `WOLT_NAME` even when this process
        # was only handed `WOLTSPACE_WOLT_NAME` (and the reverse).
        source = export_both(os.environ)
        values = [
            shlex.quote(f"{key}={_session_env_value(key, source[key])}")
            for key in _SESSION_ENV_KEYS
            if source.get(key) not in (None, "")
        ]
        return f"env {' '.join(values)} {command}" if values else command

    def _run_launch(self, argv: list[str], action: str) -> subprocess.CompletedProcess:
        try:
            return self._run(argv, capture_output=True, text=True, check=True, timeout=_TMUX_TIMEOUT)
        except subprocess.CalledProcessError as exc:
            raise TmuxLaunchError(
                exc.returncode, exc.cmd, output=exc.output, stderr=exc.stderr, action=action
            ) from exc

    def spawn(self, session_id: str, cwd: str, command: str) -> RuntimeHandle:
        """Create one named tmux session and return its exact initial pane.

        `new-session -d` returns as soon as tmux has forked, so the timeout is
        a safety net against a wedged tmux server rather than a normal outcome.
        If it does fire the caller sees an exception while tmux may already
        have the session — the registry record is then "running" with no
        handle, which reconcile()/the vulture resolve on their next pass.
        """
        result = self._run_launch(
            [
                self.tmux, "new-session", "-d", "-P", "-F", "#{pane_id}",
                "-s", session_id, "-c", cwd, self._launch_command(command),
            ],
            "tmux new-session",
        )
        stdout = result.stdout if isinstance(result.stdout, str) else ""
        pane_id = stdout.strip() if stdout.strip().startswith("%") else ""
        return RuntimeHandle(session_id, session_id, pane_id)

    def spawn_in_session(
        self,
        handle: RuntimeHandle,
        cwd: str,
        command: str,
    ) -> RuntimeHandle:
        """Create a dedicated window in an existing session.

        Recovery must never paste a restart command into an arbitrary surviving
        user pane. A detached new window preserves the existing layout while
        giving the agent a fresh execution surface with an exact returned ID.
        """
        result = self._run_launch(
            [
                self.tmux, "new-window", "-d", "-P", "-F", "#{pane_id}",
                "-t", f"={handle.tmux_session_name}", "-c", cwd, self._launch_command(command),
            ],
            "tmux new-window",
        )
        stdout = result.stdout if isinstance(result.stdout, str) else ""
        pane_id = stdout.strip() if stdout.strip().startswith("%") else ""
        return handle.at_pane(pane_id)

    def paste(
        self,
        handle: RuntimeHandle,
        text: str,
        settle: float = 0.0,
        *,
        process_names: Iterable[str] | None = None,
    ) -> None:
        exact = self.resolve_delivery_pane(handle, process_names)
        target = exact.pane_id
        buffer_id = _SAFE_BUFFER.sub("-", exact.woltspace_session_id)
        buffer_name = f"paste-{buffer_id}"
        self._run(
            [self.tmux, "send-keys", "-t", target, "-X", "cancel"],
            check=False,
            timeout=_TMUX_TIMEOUT,
        )
        # The text goes in on stdin, never as an argument: tmux refuses a
        # command over its message size ("command too long", ~16 KB), so a
        # large opening prompt passed to set-buffer was never pasted.
        self._run(
            [self.tmux, "load-buffer", "-b", buffer_name, "-"],
            input=text,
            text=True,
            check=True,
            timeout=_TMUX_TIMEOUT,
        )
        # -p = bracketed paste: tmux wraps the text in ESC[200~ ... ESC[201~
        # when the pane's program asked for it (claude and codex both do).
        # Without it the TUI sees a burst of keystrokes and has to guess where
        # the paste ends; claude folded the Enter below into its guessed paste
        # as a newline and left most messages sitting unsent in the composer.
        # A program that never enabled bracketed paste gets the raw text, as
        # before.
        self._run(
            [self.tmux, "paste-buffer", "-p", "-b", buffer_name, "-d", "-t", target],
            check=True,
            timeout=_TMUX_TIMEOUT,
        )
        if settle > 0:
            self._sleep(settle)
        self._run(
            [self.tmux, "send-keys", "-t", target, "Enter"],
            check=True,
            timeout=_TMUX_TIMEOUT,
        )

    def capture(self, handle: RuntimeHandle, start: str | None = "-30") -> str:
        """Capture a pane's contents.

        start is the -S history offset; pass None for the visible pane only.
        That distinction matters: callers watching for a marker to *clear*
        (deliver_boot_prompt's repaint gate) must not see scrollback, or the
        marker never disappears and the gate never opens.
        """
        exact = self.resolve_delivery_pane(handle)
        command = [self.tmux, "capture-pane", "-t", exact.pane_id, "-p"]
        if start is not None:
            command += ["-S", start]
        result = self._run(
            command,
            capture_output=True,
            text=True,
            check=True,
            timeout=_TMUX_TIMEOUT,
        )
        return result.stdout if isinstance(result.stdout, str) else ""

    def input_ready(self, handle: RuntimeHandle) -> bool | None:
        """Whether the program in this handle's exact pane has its terminal raw.

        Asked of the persisted pane id and never of the session: tmux resolves
        a session name to whichever pane is active, and the probe has to read
        the same pane the paste goes to. A handle without a pane id therefore
        has no answer. Neither readiness nor liveness — see `tty_is_raw`;
        readiness is `agent_age`. Callers ask it only of a pane the agent
        process was already found in, and only report what it says.

        None when the pane has no tty, the tty can't be opened, or termios
        fails, and the caller pastes as it did before the probe existed.
        """
        if not handle.pane_id.startswith("%"):
            return None
        try:
            result = self._run(
                [self.tmux, "display-message", "-p", "-t", handle.pane_id, "#{pane_tty}"],
                capture_output=True,
                text=True,
                check=True,
                timeout=_TMUX_TIMEOUT,
            )
        except (subprocess.SubprocessError, OSError):
            return None
        tty = result.stdout.strip() if isinstance(result.stdout, str) else ""
        return tty_is_raw(tty) if tty else None

    def agent_age(
        self,
        handle: RuntimeHandle,
        process_names: Iterable[str],
    ) -> int | None:
        """Whole seconds since the youngest wanted process in this exact pane started.

        Readiness is how long the agent has been up: raw mode comes too early
        to tell (see `tty_is_raw`). Read off the process, never the record: a
        revive puts a new pid under an old record.
        The youngest match answers, so a relaunch beneath an older process is
        not mistaken for one long up. Matching is the same comm-or-script test
        agent detection uses, walked from this one pane only.

        None when the pane is not this session's, nothing in it matches, or
        ps can't be read or parsed.
        """
        if not handle.pane_id.startswith("%"):
            return None
        pane = next(
            (p for p in self.panes_for_session(handle.tmux_session_name)
             if p.pane_id == handle.pane_id),
            None,
        )
        if pane is None or not pane.pane_pid:
            return None
        table = self._process_table()
        if table is None:
            return None
        children, commands, scripts = table
        wanted = set(process_names)
        matched: set[str] = set()
        queue = [pane.pane_pid]
        seen: set[str] = set()
        while queue:
            pid = queue.pop()
            if pid in seen:
                continue
            seen.add(pid)
            if commands.get(pid) in wanted or scripts.get(pid) in wanted:
                matched.add(pid)
            queue.extend(children.get(pid, []))
        if not matched:
            return None
        ages = []
        for line in (self._ps("pid=,etime=") or "").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0] in matched:
                seconds = _etime_seconds(parts[1])
                if seconds is not None:
                    ages.append(seconds)
        return min(ages) if ages else None

    def last_keys(self, timeout: float | None = None) -> dict[str, int]:
        """Unix time each session was last used, by session name.

        tmux keeps this itself (`session_activity`): a client attaching and
        every keystroke from an attached client move it, the lodge's browser
        terminal included. Output, `send-keys` and `paste-buffer` do not
        (checked on tmux 3.6), so an agent's redraws and the lodge's own
        deliveries never count. One call covers every session. Raises when
        tmux cannot answer, so callers treat unknown as in use.
        timeout: a shorter bound than the usual tmux one.
        """
        result = self._run(
            [self.tmux, "list-sessions", "-F", "#{session_name}\t#{session_activity}"],
            capture_output=True,
            text=True,
            check=True,
            timeout=timeout or _TMUX_TIMEOUT,
        )
        stamps: dict[str, int] = {}
        for line in str(result.stdout).splitlines():
            name, _, stamp = line.rpartition("\t")
            if name and stamp.isdigit():
                stamps[name] = int(stamp)
        return stamps

    def stop(self, handle: RuntimeHandle) -> bool:
        """Kill the tmux session, then whatever it started that outlived it.

        True means only that `kill-session` succeeded. kill-session hangs up
        each pane's foreground group; a child that called setsid or ignores
        SIGHUP would live on under PID 1. So every process below the
        session's panes is noted first, as (pid, start time), and after the
        kill each one still alive as that same process gets SIGTERM, then
        SIGKILL: per pid, never a group. Nothing is signalled when the kill
        fails, nor any process whose identity can't be read or has changed.
        """
        started = time.monotonic()
        try:
            noted = self._session_processes(handle.tmux_session_name)
        except (OSError, ValueError, subprocess.SubprocessError):  # unknown: today's stop, nothing swept
            noted = {}
        try:
            self._run(
                [self.tmux, "kill-session", "-t", f"={handle.tmux_session_name}"],
                capture_output=True,
                check=True,
                timeout=_TMUX_TIMEOUT,
            )
        except (subprocess.SubprocessError, OSError):
            return False
        self._sweep(noted, started)  # never raises: every read answers None, every kill error is caught
        return True

    def _session_processes(self, session_name: str) -> dict[int, str]:
        """pid -> start time of every process below this session's panes.

        Only from the real process table, and only below panes that really
        are children of a running tmux server named by this tmux: an answer
        from anything else (a stand-in runner, a reused pid) notes nothing.
        Never the caller, its ancestors, PID 1 or the tmux server.
        """
        panes = self.panes_for_session(session_name)
        if not panes:
            return {}
        result = self._run(
            [self.tmux, "display-message", "-p", "-t", f"={session_name}", "#{pid}"],
            capture_output=True, text=True, check=True, timeout=_SWEEP_PS_TIMEOUT,
        )
        server = int(str(result.stdout).strip())
        procs = proc_identity.table(_SWEEP_PS_TIMEOUT)
        if not procs or not procs.get(server, (0, ""))[1].startswith("tmux"):
            return {}
        spared = {1, server}
        pid = os.getpid()
        while pid > 1 and pid not in spared:
            spared.add(pid)
            pid = procs.get(pid, (0, ""))[0]
        children: dict[int, list[int]] = {}
        for child, (parent, _) in procs.items():
            children.setdefault(parent, []).append(child)
        queue = [int(p.pane_pid) for p in panes
                 if p.pane_pid.isdigit() and procs.get(int(p.pane_pid), (0, ""))[0] == server]
        noted: dict[int, str] = {}
        while queue:
            pid = queue.pop()
            if pid in noted or pid in spared:
                continue
            start = proc_identity.start_time(pid, _SWEEP_PS_TIMEOUT)
            if start is not None:
                noted[pid] = start
            queue.extend(children.get(pid, []))
        return noted

    def _sweep(self, noted: dict[int, str], started: float) -> None:
        """Signal the noted processes still alive as themselves; return as soon as none is."""
        def alive() -> list[int]:
            return [pid for pid, start in noted.items()
                    if proc_identity.start_time(pid, _SWEEP_PS_TIMEOUT) == start]

        deadline = started + _SWEEP_BUDGET
        left = alive()
        for sig, wait in ((signal.SIGTERM, _SWEEP_TERM_AFTER), (signal.SIGKILL, _SWEEP_KILL_AFTER), (None, 0.0)):
            until = min(time.monotonic() + wait, deadline) if sig else deadline
            while left and time.monotonic() < until:
                time.sleep(_SWEEP_STEP)
                left = alive()
            if not left or sig is None or time.monotonic() >= deadline:
                return
            for pid in left:
                if proc_identity.start_time(pid, _SWEEP_PS_TIMEOUT) != noted[pid]:
                    continue  # gone, or no longer that process: never signalled
                try:
                    os.kill(pid, sig)
                except (ProcessLookupError, PermissionError):
                    pass
            left = alive()

    # -- process inspection ------------------------------------------------

    def _ps(self, fields: str) -> str | None:
        """One `ps -axo <fields>` snapshot as raw text, or None if ps failed."""
        try:
            result = self._run(
                # The field-name '=' form suppresses headers on both GNU ps
                # (Linux/container) and BSD ps (macOS/native).
                [self.context.ps_bin, "-axo", fields],
                capture_output=True,
                text=True,
                check=False,
                timeout=_TMUX_TIMEOUT,
            )
        except (subprocess.SubprocessError, OSError):
            return None
        return result.stdout if isinstance(result.stdout, str) else ""

    def _process_table(
        self,
    ) -> tuple[dict[str, list[str]], dict[str, str], dict[str, str]] | None:
        """One process snapshot as (pid → child pids, pid → comm, pid → script).

        Two ps calls rather than one. BSD ps only lets the *last* requested
        column run to full width — asking for `comm=,args=` together truncates
        comm to 16 characters ("/Applications/Go"), which would silently break
        every harness match on macOS. Each field set therefore gets its own
        call with the wide column last, and both stay exact.

        The second call exists because `comm` reports the interpreter, never
        the script: `run-session.sh` shows up as plain `bash` on macOS and as
        `bash` on GNU ps too, so a table of comms alone can never see the
        launching shim. `scripts` carries, for interpreter processes only, the
        basename of the file they were handed on the command line.
        """
        stdout = self._ps("pid=,ppid=,comm=")
        if stdout is None:
            return None

        children: dict[str, list[str]] = {}
        commands: dict[str, str] = {}
        for line in stdout.splitlines():
            # split(None, 2) keeps a command containing a space in one piece;
            # a plain split() would hand back its first word as the comm.
            parts = line.split(None, 2)
            if len(parts) >= 3:
                pid, parent = parts[0], parts[1]
                children.setdefault(parent, []).append(pid)
                commands[pid] = _comm_name(parts[2])

        # A failed argv snapshot is not a failed table: fall back to comms
        # alone, which is exactly the pre-shim behaviour.
        scripts: dict[str, str] = {}
        argv = self._ps("pid=,args=")
        for line in (argv or "").splitlines():
            parts = line.split(None, 1)
            if len(parts) < 2:
                continue
            name = _script_name(commands.get(parts[0], ""), parts[1])
            if name:
                scripts[parts[0]] = name
        return children, commands, scripts

    def _shared_process_table(
        self, panes: list[TmuxPane],
    ) -> tuple[dict[str, list[str]], dict[str, str], dict[str, str]] | None:
        """A process snapshot at most PROCESS_SNAPSHOT_MAX_AGE old, shared across callers.

        Only the batched list path uses this; per-session checks before a
        delivery or a reap still take their own snapshot. A pane missing from
        the shared snapshot means a session started after it was taken, so
        that caller takes a fresh one: a new session never reads as orphaned
        because of the cache. An agent that died inside the window can read
        alive for that long, which is the direction every caller already
        tolerates ("undetermined is never dead").

        The cache is keyed by the runner and ps binary, so a runtime built
        around a test double never sees another runtime's processes.
        """
        global _snapshot
        key = (self._run, self.context.ps_bin)
        with _snapshot_lock:
            cached = _snapshot
            if (
                cached is not None
                and cached[0] == key
                and time.monotonic() - cached[1] < PROCESS_SNAPSHOT_MAX_AGE
                and all(p.pane_pid in cached[2][1] for p in panes if p.pane_pid)
            ):
                return cached[2]
            taken_at = time.monotonic()
            table = self._process_table()
            _snapshot = (key, taken_at, table) if table is not None else None
            return table

    def _panes_running(
        self,
        panes: list[TmuxPane],
        process_names: Iterable[str],
        table: tuple[dict[str, list[str]], dict[str, str], dict[str, str]] | None = None,
    ) -> list[TmuxPane]:
        """Subset of panes whose process tree contains one of process_names."""
        table = table or self._process_table()
        if table is None:
            return []
        children, commands, scripts = table
        wanted = set(process_names)

        matched = []
        for pane in panes:
            if not pane.pane_pid:
                continue
            queue = [pane.pane_pid]
            seen: set[str] = set()
            while queue:
                pid = queue.pop()
                if pid in seen:
                    continue
                seen.add(pid)
                # comm answers for real binaries (claude, codex); the script
                # name answers for our own shebang wrappers, which comm only
                # ever reports as their interpreter.
                if commands.get(pid) in wanted or scripts.get(pid) in wanted:
                    matched.append(pane)
                    break
                queue.extend(children.get(pid, []))
        return matched

    def _matching_panes_for_handle(
        self,
        handle: RuntimeHandle,
        process_names: Iterable[str],
    ) -> list[TmuxPane] | None:
        """Panes of this session whose process tree carries a wanted process.

        None means "can't tell" — the session is gone, or ps was unreadable.
        [] means the session exists and no pane carries one.

        Scoped to the persisted pane while that pane lives.  Once it has
        vanished the whole session is searched instead: a missing pane is not
        evidence the agent left the session, and searching wide keeps this in
        step with `resolve_delivery_pane`.
        """
        panes = self.panes_for_session(handle.tmux_session_name)
        if not panes:
            return None
        if handle.pane_id:
            scoped = [pane for pane in panes if pane.pane_id == handle.pane_id]
            if scoped:
                panes = scoped
        table = self._process_table()
        if table is None:
            return None
        return self._panes_running(panes, process_names, table)

    def resolve_process_handle(
        self,
        handle: RuntimeHandle,
        process_names: Iterable[str],
    ) -> RuntimeHandle | None:
        """Return a handle addressed where a wanted process was found.

        The contract returns the runtime-neutral handle callers need rather
        than exposing tmux's pane inventory outside this driver.  None covers
        both "not found" and "undetermined"; callers that must distinguish
        uncertainty use `has_descendant_process` instead.
        """
        matched = self._matching_panes_for_handle(handle, process_names)
        if not matched:
            return None
        return handle.at_pane(matched[0].pane_id)

    def has_descendant_process(
        self,
        handle: RuntimeHandle,
        process_names: Iterable[str],
    ) -> bool | None:
        """Whether any pane of this session carries a wanted process.

        None means undetermined (session gone, or ps unreadable) — callers
        treat that as "don't act", never as "dead".
        """
        matched = self._matching_panes_for_handle(handle, process_names)
        if matched is None:
            return None
        return bool(matched)

    def sessions_with_process(
        self,
        process_names: Iterable[str],
    ) -> set[str] | None:
        """Every tmux session carrying a wanted process — in two calls total.

        The batched form of `has_descendant_process`, for `list()`: one
        `list-panes -a` plus one `ps` for the whole server instead of two
        forks per session. Session-wide by construction (it never scopes to a
        persisted pane), which is the right definition for liveness — a
        vanished pane is not evidence the agent left the session.

        None means undetermined (the process table could not be read), and is
        never "nothing is alive": callers fall back to tmux presence rather
        than declaring every session dead because ps hiccupped.
        """
        panes = self.all_panes()
        if not panes:
            # No tmux server, or no panes at all. Genuinely empty, not unknown.
            return set()
        table = self._shared_process_table(panes)
        if table is None:
            return None
        return {
            pane.session_name
            for pane in self._panes_running(panes, process_names, table)
        }


# ---------------------------------------------------------------------------
# Shared factory
# ---------------------------------------------------------------------------
#
# One seam for the whole application.  Every caller goes through this rather
# than constructing a runtime inline, so a test that substitutes the runtime
# substitutes it everywhere — otherwise a faked paste sits next to a real tmux
# process walk in the same call.

_installed: SessionRuntime | None = None


def get_runtime() -> SessionRuntime:
    """The process-control boundary. Substitute it with set_runtime in tests.

    Not cached: building one is free (it holds no connection and looks its
    runner up per call), and a fresh instance keeps the late-bound subprocess
    lookup honest for callers that patch the module underneath it.
    """
    return _installed if _installed is not None else TmuxSessionRuntime()


def set_runtime(runtime: SessionRuntime | None) -> None:
    """Install a runtime for every call site (None restores the tmux default)."""
    global _installed
    _installed = runtime
