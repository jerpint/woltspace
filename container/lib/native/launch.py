"""Per-session native backend supervisor: `launch.py <codex|opencode|hermes> <engine argv...>`.

A wrapper execs this instead of the engine when its launch carries a native
attempt (WOLTSPACE_NATIVE_DIR). It starts the session's OWN backend (never a
shared daemon) in its own process session, runs the engine's TUI against it
in the foreground of the pane, publishes the engine-derived identity to the
attempt's ready.json, and when the TUI ends retires the attempt before
stopping the backend. Model and permission policy from the original argv are
carried to the backend, which is where turns actually run.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import chat_mirror
from harnesses import POLICY_FLAGS
from native_adapters import (
    ASSETS,
    KINDS,
    RETIRED,
    announce_ready,
    clear_state,
    retire,
    write_ready,
    write_state,
)

CODEX_BYPASS = "--dangerously-bypass-approvals-and-sandbox"
CODEX_CONFIG = {  # each level of POLICY_FLAGS["codex"] as app-server config; a level missing here is refused
    "prompt": ['approval_policy="on-request"', 'sandbox_mode="workspace-write"'],
    # --approve-for-me, from its help: "automatic review using the workspace-write sandbox".
    "auto": ['approval_policy="on-request"', 'approvals_reviewer="auto_review"', 'sandbox_mode="workspace-write"',
             "sandbox_workspace_write.network_access=true"],
    "bypass": ['approval_policy="never"', 'sandbox_mode="danger-full-access"'],
}
DISCOVERY = FIRST_STATE = 10.0  # seconds: one thread discovery pass; a connection's first usable status
BACKOFF, BACKOFF_CAP = 0.5, 10.0  # the codex observer's pause after each try, doubling to the cap
log = logging.getLogger("native.launch")


def _value(argv: list[str], *flags: str) -> str | None:
    for i, word in enumerate(argv[:-1]):
        if word in flags:
            return argv[i + 1]
    return None


def _codex_level(argv: list[str], start: int) -> tuple[int, list[str]]:
    """The lodge's policy block at argv[start]: its length and app-server config, or ValueError.
    The errors name no argv word: the prompt and paths stay out of the pane."""
    blocks = [(flags, mode) for mode, table in POLICY_FLAGS["codex"].items()
              for flags in (table.values() if isinstance(table, dict) else [table]) if flags]
    for flags, mode in sorted(blocks, key=lambda block: -len(block[0])):  # longest first: no prefix wins
        if argv[start:start + len(flags)] == flags:
            if mode not in CODEX_CONFIG:
                raise ValueError(f"codex: no backend config for the {mode} permission level")
            return len(flags), CODEX_CONFIG[mode]
    raise ValueError("codex: the launch has none of the permission flags woltspace sets")


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def plan_codex(argv: list[str], directory: Path) -> dict:
    """App-server on the attempt's unix socket with the TUI's model/policy; the TUI connects --remote."""
    sock = directory / "app.sock"
    config = []
    if model := _value(argv, "-m", "--model"):
        config += ["-c", f"model={json.dumps(model)}"]
    # The lodge's order: [resume <id>] [--no-daemon] <policy block> [-m <model>] [prompt]. Only the
    # block in its place is policy: a prompt that looks like a flag (or --no-daemon) stays the prompt.
    at = 2 if argv[:1] == ["resume"] else 0
    start = at + (argv[at:at + 1] == ["--no-daemon"])
    length, policy = _codex_level(argv, start)  # never a backend without the launch's policy
    config += [part for item in policy for part in ("-c", item)]
    # A remote resume refuses permission flags; the server's config above carries the policy.
    drop = range(at, start + length if at else start)
    tui = [word for i, word in enumerate(argv) if i not in drop]
    tui[at:at] = ["--remote", f"unix://{sock}"]
    return {"backend": ["codex", "app-server", *config, "--listen", f"unix://{sock}"], "backend_env": {},
            "tui": ["codex", *tui], "tui_env": {}, "sock": str(sock),
            "resume_id": argv[1] if at else None}


def plan_opencode(argv: list[str], directory: Path, cwd: str) -> dict:
    """`opencode serve` on an explicit free port with its own password; the TUI connects with --server.

    OpenCode 2 has no --model flag, so the model is the server's config
    default, and --auto becomes {"*": "allow"}, merged over the user's config
    so a rule that explicitly denies stays a deny, as --auto keeps it.
    """
    port, password = free_port(), secrets.token_urlsafe(24)
    config = {}
    if model := _value(argv, "-m", "--model"):
        config["model"] = model
    if "--auto" in argv:
        config["permission"] = {"*": "allow"}
    env = {"OPENCODE_SERVER_PASSWORD": password}
    if config:
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
    url = f"http://127.0.0.1:{port}"
    return {"backend": ["opencode", "serve", "--hostname", "127.0.0.1", "--port", str(port)], "backend_env": env,
            "tui": ["opencode", "--server", url], "tui_env": env, "cwd": cwd,
            "port": port, "password": password, "resume_id": _value(argv, "-s", "--session")}


def plan_hermes(argv: list[str], directory: Path, attempt: str, python: str) -> dict:
    """Our gateway on Hermes's own interpreter; `hermes chat --tui` attaches through HERMES_TUI_GATEWAY_URL.

    The flags `hermes chat` would turn into its own gateway's env are given to
    this gateway instead, since that is where the agent runs.
    """
    port = free_port()
    env = {}
    if model := _value(argv, "-m", "--model"):
        env["HERMES_MODEL"] = env["HERMES_INFERENCE_MODEL"] = model
    if provider := _value(argv, "--provider"):
        env["HERMES_TUI_PROVIDER"] = env["HERMES_INFERENCE_PROVIDER"] = provider
    if "--yolo" in argv:
        env["HERMES_YOLO_MODE"] = "1"
    tui = list(argv)
    if "--tui" not in tui:  # only Hermes's own TUI attaches to a gateway; the classic REPL runs its agent in-process
        tui.insert(1 if tui[:1] == ["chat"] else 0, "--tui")
    return {"backend": [python, str(ASSETS / "hermes_gateway.py"), str(port), str(directory), attempt],
            "backend_env": env, "tui": ["hermes", *tui],
            "tui_env": {"HERMES_TUI_GATEWAY_URL": f"ws://127.0.0.1:{port}/ws"}, "port": port}


def _codex_rpc(sock: str, calls: list[tuple[str, dict]], strict: bool = False,
               deadline: float | None = None) -> list[dict]:
    """strict: an error reply raises instead of reading as an empty result. deadline (monotonic):
    the whole exchange ends there, however many notifications arrive (TimeoutError)."""
    from websockets.sync.client import unix_connect

    def left():
        if deadline is None:
            return 5
        if (rest := deadline - time.monotonic()) <= 0:
            raise TimeoutError("codex app-server: no reply before the deadline")
        return min(5, rest)
    with unix_connect(sock, "ws://localhost/", open_timeout=left()) as conn:
        out, n = [], 0
        for method, params in [("initialize", {"clientInfo": {"name": "woltspace-native", "version": "1"}}), *calls]:
            n += 1
            conn.send(json.dumps({"id": n, "method": method, "params": params}))
            while (reply := json.loads(conn.recv(timeout=left()))).get("id") != n:
                pass
            if n == 1:
                conn.send(json.dumps({"method": "initialized"}))
            elif strict and "error" in reply:
                raise RuntimeError(f"{method}: {reply['error'].get('message', '')[:200]}")
            else:
                out.append(reply.get("result") or {})
        return out


def codex_thread(plan: dict, cwd: str, deadline: float | None = None) -> str | None:
    """The TUI's thread on this private app-server: the one user thread it has loaded, in this cwd.

    Only threads THIS server process loaded count (not the wolt's CODEX_HOME
    history), and only the engine's own user threads: codex also loads
    ephemeral helper threads (threadSource "thread_title") in the same cwd.
    A resume must come back as exactly the expected id. deadline (monotonic) bounds both calls.
    """
    [loaded] = _codex_rpc(plan["sock"], [("thread/loaded/list", {})], deadline=deadline)
    ids = [t if isinstance(t, str) else t.get("id") for t in loaded.get("data", [])]
    reads = _codex_rpc(plan["sock"], [("thread/read", {"threadId": i}) for i in ids], deadline=deadline)
    main = [r.get("thread", {}) for r in reads]
    main = [t["id"] for t in main if t.get("threadSource") == "user" and not t.get("ephemeral")
            and not t.get("parentThreadId") and t.get("cwd") == cwd]
    if plan["resume_id"]:
        return plan["resume_id"] if plan["resume_id"] in main else None
    return main[0] if len(main) == 1 else None


class CodexMirror:
    """A codex thread's turns, for chat_mirror: what the owner typed there and the turn's last words.

    Codex has no hook that hands these over, so each change of busy/idle reads the thread's newest turn:
    its user messages when it starts or ends, its last answer when it ends. The first look after a
    connection only notes what is there (quiet), so a watch that came back never repeats a turn; one that
    ended while the watch was down is not shown. Never raises: the watch comes first."""

    PROMPT_WAIT = 2.0  # seconds a new turn's prompt is waited for

    def __init__(self, sock: str, thread: str, session: str | None = None, wolts_dir: str | None = None):
        self.sock, self.thread = sock, thread
        self.session = os.environ.get("WOLTSPACE_WOLT_SESSION", "") if session is None else session
        self.wolts_dir = wolts_dir or os.environ.get("WOLTSPACE_WOLTS_DIR", "/workspace/wolts")
        self.seen: set[str] = set()   # ids of user messages already handed over
        self.ended: str | None = None  # the turn whose end was handed over

    def newest(self) -> dict:
        [turns] = _codex_rpc(self.sock, [("thread/turns/list", {"threadId": self.thread, "limit": 1,
                                                                "itemsView": "full"})],
                             strict=True, deadline=time.monotonic() + 5)
        return (turns.get("data") or [{}])[0]

    def look(self, active: bool, quiet: bool = False) -> None:
        if not self.session or not self.sock or not chat_mirror.enabled(self.wolts_dir):
            return
        try:
            turn = self.newest()
            # A turn that just began may not list its prompt yet. It is waited for briefly, so the prompt is
            # handed over before the turn's own words and not after them.
            until = time.monotonic() + self.PROMPT_WAIT
            while active and not quiet and not self.unseen(turn) and time.monotonic() < until:
                time.sleep(0.25)
                turn = self.newest()
            self.take(turn, active, quiet)
        except Exception:
            log.debug("codex mirror: look failed", exc_info=True)

    def unseen(self, turn: dict) -> list[dict]:
        return [i for i in turn.get("items") or [] if i.get("type") == "userMessage" and i.get("id") not in self.seen]

    def take(self, turn: dict, active: bool, quiet: bool = False) -> None:
        items = turn.get("items") or []
        for item in self.unseen(turn):
            self.seen.add(item.get("id"))
            text = "\n".join(part.get("text") or "" for part in item.get("content") or []
                             if part.get("type") == "text").strip()
            if text and not quiet:
                chat_mirror.report(self.wolts_dir, self.session, "UserPromptSubmit", text)
        if active or not turn.get("id") or turn.get("id") == self.ended:
            return
        self.ended = turn["id"]
        answers = [i for i in items if i.get("type") == "agentMessage" and (i.get("text") or "").strip()]
        final = [i for i in answers if i.get("phase") != "commentary"] or answers
        if not quiet:  # an empty Stop still ends the chat's "working" sign
            chat_mirror.report(self.wolts_dir, self.session, "Stop", final[-1]["text"].strip() if final else "")


def watch_codex(sock: str, thread: str, directory: Path, attempt: str, on_known=None) -> bool:
    """Busy/idle from the app-server's thread/status/changed for this thread; announce each turn's end.
    on_known runs once the first status is written; when the watch ends the state is unknown again.
    The first usable status must come within FIRST_STATE seconds of connecting, whatever else arrives.
    True when this connection saw a usable status."""
    from websockets.sync.client import unix_connect
    try:
        return _watch_codex(unix_connect(sock, "ws://localhost/", open_timeout=5), thread, directory, attempt, on_known,
                            CodexMirror(sock, thread))
    finally:
        clear_state(directory)


def _watch_codex(conn, thread, directory, attempt, on_known, mirror=None):
    from websockets.exceptions import ConnectionClosed
    with conn:
        conn.send(json.dumps({"id": 1, "method": "initialize",
                              "params": {"clientInfo": {"name": "woltspace-native", "version": "1"}}}))
        conn.send(json.dumps({"method": "initialized"}))
        conn.send(json.dumps({"id": 2, "method": "thread/read", "params": {"threadId": thread}}))
        first, active, deadline = True, False, time.monotonic() + FIRST_STATE
        mirror = mirror or CodexMirror("", thread)
        while True:
            left = deadline - time.monotonic() if first else None  # one deadline: other frames never extend it
            try:
                if left is not None and left <= 0:
                    raise TimeoutError
                message = json.loads(conn.recv(timeout=left))
            except (TimeoutError, ConnectionClosed):
                return not first  # closed, or no usable status in time: the observer connects again
            if message.get("id") == 2:
                status = ((message.get("result") or {}).get("thread") or {}).get("status") or {}
            elif message.get("method") == "thread/status/changed" and message["params"].get("threadId") == thread:
                status = message["params"].get("status") or {}
            else:
                continue
            if status.get("type") not in ("active", "idle"):
                continue  # an error or an unknown status leaves it unknown
            now = status.get("type") == "active"
            if not write_state(directory, now, os.getpid()):
                return not first  # retired
            if first or now != active:
                mirror.look(now, quiet=first)
            if on_known:
                on_known()
                on_known = None
            elif (first or active) and not now:  # a turn ended, possibly while the watch was down
                announce_ready(attempt, "turn_end")
            first, active = False, now


def observe_codex(plan: dict, cwd: str, directory: Path, native: dict, alive) -> None:
    """The attempt's one observer, for as long as its backend is alive and it is not retired: a TUI
    held at a trust prompt makes its thread, and its first status, late by any amount of time.
    Each discovery pass and each first status is bounded; every try is followed by a capped pause,
    back to the shortest once a watch saw a status (a drop after a working connection, not a failing try)."""
    thread, pause, published = None, BACKOFF, []  # ready once a first busy/idle is known; rewatch after a drop
    while alive() and not (directory / RETIRED).exists():
        try:
            thread = thread or codex_thread(plan, cwd, time.monotonic() + DISCOVERY)
            if thread:
                ready = {"kind": native["kind"], "attempt": native["attempt"], "sock": plan["sock"],
                         "thread": thread, "session_id": thread}
                if watch_codex(plan["sock"], thread, directory, native["attempt"],
                               None if published else lambda ready=ready: published.append(write_ready(directory, ready))):
                    pause = BACKOFF
        except Exception:  # any failure leaves the state unknown until it is seen again
            log.debug("codex observer: try failed", exc_info=True)
        time.sleep(pause)
        pause = min(pause * 2, BACKOFF_CAP)


def _opencode_api(plan: dict, method: str, path: str, body=None):
    import base64
    auth = base64.b64encode(f"opencode:{plan['password']}".encode()).decode()
    request = urllib.request.Request(f"http://127.0.0.1:{plan['port']}{path}", method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=5) as answer:
        return json.loads(answer.read() or b"null")


class OpencodeMirror:
    """An opencode session's turns, for chat_mirror, from the server's own event stream: a prompt as it is
    queued, whoever sent it, and the last text of a run when the run ends. Never raises."""

    ENDED = ("session.execution.succeeded", "session.execution.failed", "session.execution.interrupted")

    def __init__(self, session_id: str, session: str | None = None, wolts_dir: str | None = None):
        self.id = session_id
        self.session = os.environ.get("WOLTSPACE_WOLT_SESSION", "") if session is None else session
        self.wolts_dir = wolts_dir or os.environ.get("WOLTSPACE_WOLTS_DIR", "/workspace/wolts")
        self.last = ""  # the newest text of the run that is going on

    def take(self, event: dict) -> None:
        try:
            kind, data = event.get("type"), event.get("data") or {}
            if not self.session or data.get("sessionID") != self.id:
                return
            if kind == "session.inbox.enqueued":
                item = data.get("item") or {}
                text = str((item.get("payload") or {}).get("text") or "").strip()
                if item.get("type") == "user" and text:
                    chat_mirror.report(self.wolts_dir, self.session, "UserPromptSubmit", text)
            elif kind == "session.execution.started":
                self.last = ""
            elif kind == "session.text.ended":
                self.last = str(data.get("text") or "").strip() or self.last
            elif kind in self.ENDED:  # an empty Stop still ends the chat's "working" sign
                last, self.last = self.last, ""
                chat_mirror.report(self.wolts_dir, self.session, "Stop", last)
        except Exception:
            log.debug("opencode mirror: event dropped", exc_info=True)


def _opencode_events(plan: dict):
    """The server's event stream, one decoded event at a time, until it closes."""
    import base64
    auth = base64.b64encode(f"opencode:{plan['password']}".encode()).decode()
    request = urllib.request.Request(f"http://127.0.0.1:{plan['port']}/api/event",
                                     headers={"Authorization": f"Basic {auth}", "Accept": "text/event-stream"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=3600) as stream:
        for line in stream:
            if line.startswith(b"data:"):
                try:
                    yield json.loads(line[5:])
                except ValueError:
                    continue


def observe_opencode(plan: dict, session_id: str, alive) -> None:
    """Hand the session's turns to chat_mirror for as long as its backend lives. The stream is only held
    while the lodge has the mirror on; a stream that drops is opened again after a capped pause."""
    mirror, pause = OpencodeMirror(session_id), BACKOFF
    while alive():
        if not chat_mirror.enabled(mirror.wolts_dir):
            time.sleep(5)
            continue
        try:
            for event in _opencode_events(plan):
                pause = BACKOFF
                mirror.take(event)
                if not chat_mirror.enabled(mirror.wolts_dir):
                    break
        except Exception:
            log.debug("opencode observer: stream ended", exc_info=True)
        time.sleep(pause)
        pause = min(pause * 2, BACKOFF_CAP)


def _wait(check, seconds: float):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if found := check():
                return found
        except Exception:
            pass
        time.sleep(0.2)
    return None


def _own_backend(command: list[str], env: dict, log: Path) -> subprocess.Popen:
    """The backend gets its own process session (no Ctrl-C or SIGHUP from the pane) and dies with us."""
    def child():
        if sys.platform.startswith("linux"):
            import ctypes
            ctypes.CDLL(None).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG
    out = open(log, "ab")
    return subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                            start_new_session=True, preexec_fn=child)


def _stop(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(5)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def main(argv: list[str]) -> int:
    harness, engine_argv = argv[0], argv[1:]
    directory, attempt = Path(os.environ["WOLTSPACE_NATIVE_DIR"]), os.environ["WOLTSPACE_NATIVE_ATTEMPT"]
    native, cwd = {"kind": KINDS[harness], "addr": str(directory), "attempt": attempt}, os.getcwd()
    if harness == "codex":
        try:
            plan = plan_codex(engine_argv, directory)
        except ValueError as refused:
            retire(native)
            print(f"woltspace: {refused}; not starting", file=sys.stderr)
            return 1
    elif harness == "opencode":
        plan = plan_opencode(engine_argv, directory, cwd)
    else:
        hermes = Path(subprocess.run(["sh", "-c", "command -v hermes"], capture_output=True, text=True).stdout.strip())
        python = hermes.read_text(errors="replace").splitlines()[0].removeprefix("#!").strip().split()[0]
        plan = plan_hermes(engine_argv, directory, attempt, python)
    backend = _own_backend(plan["backend"], {**os.environ, **plan["backend_env"]}, directory / "backend.log")
    tui = None

    def finish(*_):
        retire(native)  # invalidate before teardown
        if tui is not None and tui.poll() is None:
            tui.terminate()
        _stop(backend)

    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: (finish(), sys.exit(128 + 15)))
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl-C belongs to the TUI
    try:
        if harness == "codex":
            ok = _wait(lambda: Path(plan["sock"]).exists(), 15)
        elif harness == "opencode":
            ok = _wait(lambda: _opencode_api(plan, "GET", "/api/info") is not None, 20)
            session = plan["resume_id"] or (ok and _opencode_api(plan, "POST", "/api/session", {})["data"]["id"])
            plan["tui"] += [*(["--session", session] if session else []), plan["cwd"]]
        else:
            ok = _wait(lambda: socket.create_connection(("127.0.0.1", plan["port"]), 1).close() or True, 20)
        if not ok:
            print(f"woltspace: the {harness} backend did not start (see {directory / 'backend.log'})", file=sys.stderr)
            return 1
        tui = subprocess.Popen(plan["tui"], env={**os.environ, **plan["tui_env"]},
                               preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        if harness == "codex":
            threading.Thread(target=observe_codex, args=(plan, cwd, directory, native, lambda: backend.poll() is None),
                             daemon=True).start()
        elif harness == "opencode" and session:
            write_ready(directory, {"kind": native["kind"], "attempt": attempt, "port": plan["port"],
                                    "password": plan["password"], "session_id": session})
            threading.Thread(target=observe_opencode, args=(plan, session, lambda: backend.poll() is None),
                             daemon=True).start()
        return tui.wait()
    finally:
        finish()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
