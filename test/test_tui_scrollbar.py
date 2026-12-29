"""The browser terminal's scrollbar asks where tmux's scrollback stands and moves through it."""

import asyncio
import json
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container" / "lib"))

from server.pty_bridge import PtyBridgeError, attach_tmux, scroll_state, scroll_to


pytestmark = pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux unavailable")


def _tmux(*args):
    return subprocess.run(["tmux", *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.mark.asyncio
async def test_scroll_through_history_and_back(tmp_path):
    name = f"scroll-{uuid.uuid4().hex[:12]}"
    _tmux("new-session", "-d", "-s", name, "-x", "80", "-y", "24", "seq 200; exec sleep 60")
    attachment = None
    try:
        attachment = await attach_tmux(name, tmp_path)
        assert _tmux("show-options", "-t", name, "-v", "mouse") == "on"
        async with asyncio.timeout(5):
            while (await scroll_state(name, tmp_path))["history"] < 100:
                await attachment.read()
        history = (await scroll_state(name, tmp_path))["history"]

        # what a browser sends for one notch of the wheel: tmux scrolls, nothing is typed
        seen = b""
        async with asyncio.timeout(5):
            while b"\x1b[?1006h" not in seen:  # tmux has asked the terminal for the mouse
                seen += await attachment.read()
        in_mode = lambda: _tmux("display-message", "-p", "-t", f"={name}:", "#{pane_in_mode}")
        async with asyncio.timeout(5):
            while in_mode() != "1":  # the first notch opens tmux's scrollback
                await attachment.write("\x1b[<64;5;5M")
                await asyncio.sleep(0.1)
        await attachment.write("\x1b[<64;5;5M")
        async with asyncio.timeout(5):
            while (await scroll_state(name, tmp_path))["up"] == 0:
                await asyncio.sleep(0.05)

        await scroll_to(name, 50, tmp_path)
        assert (await scroll_state(name, tmp_path))["up"] == 50
        await scroll_to(name, 10, tmp_path)
        assert (await scroll_state(name, tmp_path))["up"] == 10
        await scroll_to(name, history + 500, tmp_path)
        # past the top stops at the top. The history can have grown by a line since it was read: the pane settles to the browser's size.
        top = await scroll_state(name, tmp_path)
        assert top["up"] == top["history"] >= history
        await scroll_to(name, 0, tmp_path)
        assert _tmux("display-message", "-p", "-t", f"={name}:", "#{pane_in_mode}") == "0"
    finally:
        if attachment is not None:
            await attachment.close()
        subprocess.run(["tmux", "kill-session", "-t", f"={name}"], capture_output=True)


@pytest.mark.asyncio
async def test_a_program_on_the_alternate_screen_has_no_scrollback(tmp_path):
    name = f"scroll-{uuid.uuid4().hex[:12]}"
    _tmux("new-session", "-d", "-s", name, "-x", "80", "-y", "24",
          "seq 200; printf '\\033[?1049h'; exec sleep 60")
    try:
        async with asyncio.timeout(5):
            while _tmux("display-message", "-p", "-t", f"={name}:", "#{alternate_on}") != "1":
                await asyncio.sleep(0.05)
        assert (await scroll_state(name, tmp_path))["history"] == 0
    finally:
        subprocess.run(["tmux", "kill-session", "-t", f"={name}"], capture_output=True)


@pytest.mark.asyncio
async def test_scrolling_refuses_a_bad_name(tmp_path):
    with pytest.raises(PtyBridgeError, match="invalid session name"):
        await scroll_to("a; kill-server", 1, tmp_path)


def test_the_terminal_socket_scrolls_the_tmux_session_it_attached(tmp_path, monkeypatch):
    """Over /tui itself, for a session whose tmux name is not its own name."""
    from starlette.testclient import TestClient

    import server.app as server_app
    from sessions import SessionRegistry

    name, pane = "pal-oak-111111", f"scroll-{uuid.uuid4().hex[:12]}"
    monkeypatch.setattr(server_app, "WOLTS_DIR", tmp_path)
    registry = SessionRegistry(tmp_path)
    registry.create(name, wolt="pal", prompt="hello")
    registry.update(name, runtime={"kind": "tmux", "tmux_session_name": pane})
    _tmux("new-session", "-d", "-s", pane, "-x", "80", "-y", "24", "seq 200; exec sleep 60")
    def give_up(*_):  # the socket has no read timeout: without this a missing answer hangs the run
        raise TimeoutError("no scroll answer")

    before = signal.signal(signal.SIGALRM, give_up)
    signal.alarm(20)
    try:
        client = TestClient(server_app.app, base_url="http://localhost:7777")
        with client.websocket_connect(f"/tui?session={name}", headers={"host": "localhost:7777"}) as ws:
            def state(**ask):
                ws.send_text(json.dumps({"type": "scroll", **ask}))
                while True:  # terminal output is text; the answer is the binary frame
                    if answer := ws.receive().get("bytes"):
                        return json.loads(answer)

            deadline = time.monotonic() + 5
            while (now := state())["history"] < 100 and time.monotonic() < deadline:
                time.sleep(0.05)
            assert now["history"] >= 100 and now["up"] == 0
            assert state(up=40)["up"] == 40
            assert state(up=0)["up"] == 0
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)
        subprocess.run(["tmux", "kill-session", "-t", f"={pane}"], capture_output=True)
