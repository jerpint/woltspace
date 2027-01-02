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
import re
import secrets
import shlex
import shutil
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
    # The owner is named as the reviewer: left to its default, codex hands each request to its own automatic
    # review, and at this level nobody is asked.
    "prompt": ['approval_policy="on-request"', 'approvals_reviewer="user"', 'sandbox_mode="workspace-write"'],
    # --approve-for-me, from its help: "automatic review using the workspace-write sandbox".
    "auto": ['approval_policy="on-request"', 'approvals_reviewer="auto_review"', 'sandbox_mode="workspace-write"',
             "sandbox_workspace_write.network_access=true"],
    "bypass": ['approval_policy="never"', 'sandbox_mode="danger-full-access"'],
}
DISCOVERY = FIRST_STATE = 10.0  # seconds: one thread discovery pass; a connection's first usable status
JOIN_AGAIN = 1.0  # seconds before a codex thread that could not be joined is tried again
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


_PYTHON_NAME_RE = re.compile(r"^python(?:\d+(?:\.\d+)*)?$")


def _is_python_executable(candidate: str) -> bool:
    return bool(candidate and _PYTHON_NAME_RE.match(Path(candidate).name.lower()))


def _hermes_python(hermes_bin: str | Path | None = None) -> str:
    """Resolve the Python interpreter that owns the installed `hermes` package.

    Handles direct shebangs (`#!/opt/hermes/bin/python`), paths containing spaces,
    `#!/usr/bin/env [-S] python3`, and shell shims (pyenv/mise/asdf/homebrew)
    by probing `hermes --version` when the entry point is not a Python script.
    """
    resolved = str(hermes_bin) if hermes_bin else (shutil.which("hermes") or "")
    if not resolved:
        raise ValueError("hermes: binary not found on PATH")
    path = Path(resolved)
    try:
        first_line = path.read_text(errors="replace").splitlines()[0]
    except (OSError, IndexError):
        first_line = ""

    if first_line.startswith("#!"):
        shebang = first_line[2:].strip()
        if shebang:
            # Handle paths containing spaces directly (e.g. `#!/Users/a b/venv/bin/python`).
            if Path(shebang).is_file() and _is_python_executable(shebang):
                return shebang
            try:
                parts = shlex.split(shebang)
            except ValueError:
                parts = shebang.split()
            if parts:
                exe = parts[0]
                if Path(exe).name == "env":
                    for token in parts[1:]:
                        if token.startswith("-") or "=" in token:
                            continue
                        found = shutil.which(token)
                        if found and _is_python_executable(found):
                            return found
                        break
                elif _is_python_executable(exe):
                    return exe

    # Fallback for shell shims (pyenv/mise/asdf/homebrew wrappers): ask `hermes --version`
    # for its install directory (`.../lib/pythonX.Y/site-packages`) and look for sibling python.
    try:
        out = subprocess.run([resolved, "--version"], capture_output=True, text=True, timeout=5).stdout
        match = re.search(r"Install directory:\s*(.+)", out)
        if match:
            site = Path(match.group(1).strip())
            for ancestor in site.parents:
                for name in ("python3", "python"):
                    cand = ancestor / "bin" / name
                    if cand.is_file() and os.access(cand, os.X_OK):
                        return str(cand)
    except (OSError, subprocess.SubprocessError):
        pass

    raise ValueError(f"hermes: could not locate Python interpreter for {resolved}")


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


class CodexApprovals:
    """Codex's approval requests for one thread, answered from the session's chat as well as from its terminal.

    The app-server sends a request to every connection that joined the thread and takes the first answer, then
    tells them all with serverRequest/resolved. So this connection joins, shows each request in the chat through
    chat_mirror.ask, and sends the owner's tap back; an answer in the terminal takes the chat's request away.
    Only Allow and Deny: never "for the session". Never raises."""

    ASKS = {"item/commandExecution/requestApproval": "command", "item/fileChange/requestApproval": "file change"}
    # The fields of a request that are shown, or that ask for nothing by themselves. Any other one that is set
    # (additionalPermissions, or what a later codex adds) is something the chat does not show.
    KNOWN = {"kind", "threadId", "turnId", "itemId", "startedAtMs", "approvalId", "environmentId", "reason",
             "networkApprovalContext", "command", "cwd", "grantRoot", "commandActions", "proposedExecpolicyAmendment",
             "proposedNetworkPolicyAmendments", "availableDecisions"}

    def __init__(self, send, thread: str, session: str | None = None, wolts_dir: str | None = None):
        self.send, self.thread = send, thread
        self.session = os.environ.get("WOLTSPACE_WOLT_SESSION", "") if session is None else session
        self.wolts_dir = wolts_dir or os.environ.get("WOLTSPACE_WOLTS_DIR", "/workspace/wolts")
        self.open: dict = {}   # request id -> (tool, tool_input), until someone answered it
        self.files: dict = {}  # a file change's item id -> (path, what is done, the change as text or None) for each file
        self.lock = threading.Lock()

    def wanted(self) -> bool:
        return bool(self.session) and chat_mirror.active(self.wolts_dir)

    def take(self, message: dict) -> None:
        try:
            method, params = message.get("method"), message.get("params") or {}
            if method == "serverRequest/resolved":
                return self.close(params.get("requestId"))
            if params.get("threadId") != self.thread:
                return
            item = params.get("item") or {}
            if method == "item/started" and item.get("type") == "fileChange":
                self.files[item.get("id")] = [(str(c.get("path")), self.kind(c.get("kind")), c.get("diff"))
                                              for c in item.get("changes") or [] if c.get("path")]
            elif method in self.ASKS and "id" in message and self.wanted():
                tool_input, whole = self.shown(method, params)
                # The connection's own number for the request, with the item's: a number can come again.
                entry = (self.ASKS[method], tool_input, f"{message['id']}:{params.get('itemId')}:{params.get('approvalId') or ''}")
                with self.lock:
                    self.open[message["id"]] = entry
                threading.Thread(target=self.wait, args=(message["id"], entry, whole), daemon=True).start()
        except Exception:
            log.debug("codex approvals: take failed", exc_info=True)

    @staticmethod
    def kind(value) -> str:
        """What a file change does, in words; empty when codex names something this does not know."""
        if not isinstance(value, dict) or value.get("type") not in ("add", "delete", "update"):
            return ""
        if set(value) - {"type", "move_path", "movePath"}:
            return ""
        moved = value.get("move_path") or value.get("movePath")
        return f"{value['type']}, moved to {moved}:" if moved else value["type"]

    def shown(self, method: str, params: dict) -> tuple[dict, bool]:
        """What the chat shows for one request, and whether that is all the request covers. Without the whole
        of it there is no Allow in the chat: the owner must not approve more than they can read."""
        reason = str(params.get("reason") or "").strip()
        clear = params.get("kind") in (None, "command") and not any(v for k, v in params.items() if k not in self.KNOWN)
        if method.startswith("item/fileChange"):
            changes = self.files.pop(params.get("itemId"), None) or []
            root = str(params.get("grantRoot") or "").strip()  # asks for a whole folder, for the session
            # The change itself: what is done to each file (add, delete, update, move) and its text.
            known = bool(changes) and all(kind and isinstance(diff, str) and diff for _, kind, diff in changes)
            lines = [", ".join(path for path, _, _ in changes) or "files",
                     *([f"write access to: {root}"] if root else []), *([f"reason: {reason}"] if reason else []),
                     *(f"{kind or 'change'} {path}:\n{diff}" for path, kind, diff in changes
                       if isinstance(diff, str) and diff)]
            return {"file_path": "\n".join(lines)}, clear and known and not root
        command, net = str(params.get("command") or "").strip(), params.get("networkApprovalContext") or {}
        cwd, place = params.get("cwd"), params.get("environmentId")
        lines = [*([command] if command else []), *([f"environment: {place}"] if place else []),
                 *([f"network access: {net.get('protocol')} {net.get('host')}"] if net else []),
                 *([f"in: {cwd}"] if isinstance(cwd, str) and cwd else []), *([f"reason: {reason}"] if reason else [])]
        return {"command": "\n".join(lines) or "a command"}, clear and bool(command or net)

    def wait(self, request, entry: tuple, whole: bool = True) -> None:
        try:
            tool, tool_input, rid = entry
            decision = chat_mirror.ask(self.wolts_dir, self.session, tool, tool_input, request=rid, whole=whole)
            with self.lock:
                still = self.open.get(request) is entry and self.open.pop(request)  # not a later one with its number
            if decision and still:
                self.send({"id": request, "result": {"decision": "accept" if decision == "allow" else "decline"}})
        except Exception:
            log.debug("codex approvals: wait failed", exc_info=True)

    def close(self, request=None) -> None:
        """The terminal answered `request`; with none named, the connection is over and every request goes."""
        with self.lock:
            gone = [self.open.pop(r) for r in ([request] if request in self.open else [] if request is not None
                                               else list(self.open))]
        for tool, tool_input, rid in gone:  # off this thread: the page may be slow, and this one reads the engine
            threading.Thread(target=chat_mirror.settled, args=(self.wolts_dir, self.session, tool, tool_input, rid),
                             daemon=True).start()


def watch_codex(sock: str, thread: str, directory: Path, attempt: str, on_known=None) -> bool:
    """Busy/idle from the app-server's thread/status/changed for this thread; announce each turn's end.
    on_known runs once the first status is written; when the watch ends the state is unknown again.
    The first usable status must come within FIRST_STATE seconds of connecting, whatever else arrives.
    True when this connection saw a usable status."""
    from websockets.sync.client import unix_connect
    try:
        return _watch_codex(unix_connect(sock, "ws://localhost/", open_timeout=5), thread, directory, attempt, on_known,
                            CodexMirror(sock, thread), CodexApprovals(None, thread))
    finally:
        clear_state(directory)


def _watch_codex(conn, thread, directory, attempt, on_known, mirror=None, approvals=None):
    from websockets.exceptions import ConnectionClosed
    lock = threading.Lock()

    def send(message: dict) -> None:
        with lock:
            conn.send(json.dumps(message))
    with conn:
        send({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "woltspace-native", "version": "1"}}})
        send({"method": "initialized"})
        send({"id": 2, "method": "thread/read", "params": {"threadId": thread}})
        first, active, deadline = True, False, time.monotonic() + FIRST_STATE
        mirror = mirror or CodexMirror("", thread)
        approvals = approvals or CodexApprovals(send, thread, session="")
        approvals.send = send
        # Approval requests go only to a connection that joined the thread, and a thread with no turn yet
        # cannot be joined: it is tried at the start, and again while a turn runs until it works.
        joined, join_at = False, time.monotonic() if approvals.wanted() else None
        try:
            while True:
                clock = time.monotonic()
                if join_at is not None and join_at <= clock:
                    send({"id": 3, "method": "thread/resume", "params": {"threadId": thread}})
                    join_at = None
                # One deadline for the first status: other frames never extend it. After it, only a join waits.
                waits = ([deadline - clock] if first else []) + ([join_at - clock] if join_at is not None else [])
                try:
                    if first and deadline <= clock:
                        raise TimeoutError
                    message = json.loads(conn.recv(timeout=max(min(waits), 0.01) if waits else None))
                except TimeoutError:
                    if first and deadline <= time.monotonic():
                        return False  # no usable status in time: the observer connects again
                    continue  # time to join
                except ConnectionClosed:
                    return not first
                reply = message.get("id") if "method" not in message else None  # the server numbers its own requests too
                if reply == 3:
                    joined = "error" not in message
                    join_at = None if joined or not active else time.monotonic() + JOIN_AGAIN
                    continue
                approvals.take(message)
                if reply == 2:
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
                if now and not joined and join_at is None and approvals.wanted():
                    join_at = time.monotonic() + JOIN_AGAIN
                if first or now != active:
                    mirror.look(now, quiet=first)
                if on_known:
                    on_known()
                    on_known = None
                elif (first or active) and not now:  # a turn ended, possibly while the watch was down
                    announce_ready(attempt, "turn_end")
                first, active = False, now
        finally:
            approvals.close()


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
    queued, whoever sent it, and the last text of a run when the run ends. Its permission requests too:
    each is asked in the session's chat, and the owner's tap goes back through `reply(request id, decision)`;
    an answer given in the terminal takes the chat's request away. Never raises."""

    ENDED = ("session.execution.succeeded", "session.execution.failed", "session.execution.interrupted")

    def __init__(self, session_id: str, session: str | None = None, wolts_dir: str | None = None, reply=None):
        self.id, self.reply = session_id, reply
        self.session = os.environ.get("WOLTSPACE_WOLT_SESSION", "") if session is None else session
        self.wolts_dir = wolts_dir or os.environ.get("WOLTSPACE_WOLTS_DIR", "/workspace/wolts")
        self.last = ""  # the newest text of the run that is going on
        self.open: dict = {}  # permission request id -> (tool, tool_input, id for the chat), until someone answered it
        self.round = 0  # how often the stream was lost: a request listed again after that is a new one for the chat
        self.lock = threading.Lock()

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
            elif kind == "permission.asked" and data.get("id") and self.reply:
                self.ask(data)
            elif kind == "permission.replied":
                self.close(data.get("requestID"))
        except Exception:
            log.debug("opencode mirror: event dropped", exc_info=True)

    def ask(self, data: dict) -> None:
        if not chat_mirror.active(self.wolts_dir):
            return
        tool, message = str(data.get("action") or "a tool"), str(data.get("message") or "")
        what = "\n".join(str(r) for r in data.get("resources") or []) or message
        more = dict(data["metadata"]) if isinstance(data.get("metadata"), dict) else {}
        # An edit carries its change as one patch for each file, as one diff, or as both.
        files, diff = more.pop("files", None), more.pop("diff", None)
        if isinstance(files, list) and files and all(isinstance(f, dict) and f.get("patch") for f in files):
            diff = "\n".join(f"{f.get('status') or 'change'} {f.get('file')}:\n{f['patch']}" for f in files)
        elif files:
            more["files"] = files
        shown = {"command": what or tool, **{k: v for k, v in (
            ("message", message if message != what else ""), ("diff", diff), ("details", more)) if v}}
        # With the stream's round: the same request is listed again after the stream came back, as a new one.
        entry = (tool, shown, f"{self.round}:{data['id']}")
        with self.lock:
            if data["id"] in self.open:
                return  # the stream told it twice
            self.open[data["id"]] = entry
        # Nothing but the action's name to show, or an edit without its change: no Allow for what cannot be read.
        whole = bool(what) and (tool != "edit" or bool(diff))
        threading.Thread(target=self.wait, args=(data["id"], entry, whole), daemon=True).start()

    def waiting(self, listed) -> None:
        """Requests that were open before the stream was: asked now, as if they had just come."""
        try:
            for request in (listed.get("data") if isinstance(listed, dict) else listed) or []:
                if isinstance(request, dict) and request.get("id") and request.get("sessionID") == self.id:
                    self.ask(request)
        except Exception:
            log.debug("opencode mirror: open requests not read", exc_info=True)

    def wait(self, request: str, entry: tuple, whole: bool = True) -> None:
        try:
            tool, tool_input, rid = entry
            decision = chat_mirror.ask(self.wolts_dir, self.session, tool, tool_input, request=rid, whole=whole)
            with self.lock:
                still = self.open.get(request) is entry and self.open.pop(request)  # not the one listed again
            if decision and still:  # once only, never "always"
                self.reply(request, "once" if decision == "allow" else "reject")
        except Exception:
            log.debug("opencode mirror: permission wait failed", exc_info=True)

    def close(self, request=None) -> None:
        """Someone answered `request`; with none named, the stream is over and every open request goes."""
        with self.lock:
            gone = [self.open.pop(r) for r in ([request] if request in self.open else [] if request is not None
                                               else list(self.open))]
            if request is None:
                self.round += 1
        for tool, tool_input, rid in gone:  # off this thread: the page may be slow, and this one reads the engine
            threading.Thread(target=chat_mirror.settled, args=(self.wolts_dir, self.session, tool, tool_input, rid),
                             daemon=True).start()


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
    """Hand the session's turns and permission requests to chat_mirror for as long as its backend lives. The
    stream is only held while the lodge has the mirror on; one that drops is opened again after a capped pause."""
    def reply(request: str, decision: str) -> None:
        _opencode_api(plan, "POST", f"/api/session/{session_id}/permission/{request}/reply", {"decision": decision})
    mirror, pause = OpencodeMirror(session_id, reply=reply), BACKOFF
    while alive():
        if not chat_mirror.active(mirror.wolts_dir):
            time.sleep(5)
            continue
        try:
            mirror.waiting(_opencode_api(plan, "GET", f"/api/session/{session_id}/permission"))
            for event in _opencode_events(plan):
                pause = BACKOFF
                mirror.take(event)
                if not chat_mirror.active(mirror.wolts_dir):
                    break
        except Exception:
            log.debug("opencode observer: stream ended", exc_info=True)
        mirror.close()  # nothing is heard of them while the stream is down: the terminal answers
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
        try:
            python = _hermes_python()
        except ValueError as refused:
            retire(native)
            print(f"woltspace: {refused}; not starting", file=sys.stderr)
            return 1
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
