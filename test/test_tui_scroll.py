"""The browser terminal turns tmux's mouse on, so the wheel scrolls its scrollback."""

import asyncio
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

from server.pty_bridge import PtyBridgeError, attach_tmux, leave_scroll


pytestmark = pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux unavailable")

WHEEL_UP = "\x1b[<64;5;5M"


def _tmux(*args):
    return subprocess.run(["tmux", *args], check=True, capture_output=True, text=True).stdout.strip()


def _in_mode(name):
    return _tmux("display-message", "-p", "-t", f"={name}:", "#{pane_in_mode}")


@pytest.mark.asyncio
async def test_the_wheel_scrolls_tmux_and_leaving_returns_to_the_live_screen(tmp_path):
    name = f"scroll-{uuid.uuid4().hex[:12]}"
    _tmux("new-session", "-d", "-s", name, "-x", "80", "-y", "24", "seq 200; exec sleep 60")
    attachment = None
    try:
        attachment = await attach_tmux(name, tmp_path)
        assert _tmux("show-options", "-t", name, "-v", "mouse") == "on"
        seen = b""
        async with asyncio.timeout(5):
            while b"\x1b[?1006h" not in seen:  # tmux has asked the terminal for the mouse
                seen += await attachment.read()
        async with asyncio.timeout(5):
            while _in_mode(name) != "1":  # the first notch opens tmux's scrollback; nothing is typed
                await attachment.write(WHEEL_UP)
                await asyncio.sleep(0.1)
        await leave_scroll(name, tmp_path)
        assert _in_mode(name) == "0"
        await leave_scroll(name, tmp_path)  # already there: nothing to do
    finally:
        if attachment is not None:
            await attachment.close()
        subprocess.run(["tmux", "kill-session", "-t", f"={name}"], capture_output=True)


@pytest.mark.asyncio
async def test_leaving_refuses_a_bad_name(tmp_path):
    with pytest.raises(PtyBridgeError, match="invalid session name"):
        await leave_scroll("a; kill-server", tmp_path)


def test_typing_after_the_wheel_goes_back_to_the_live_screen(tmp_path, monkeypatch):
    """Over /tui itself, for a session whose tmux name is not its own name."""
    from starlette.testclient import TestClient

    import server.app as server_app
    from sessions import SessionRegistry

    name, pane = "pal-oak-111111", f"scroll-{uuid.uuid4().hex[:12]}"
    monkeypatch.setattr(server_app, "WOLTS_DIR", tmp_path)
    registry = SessionRegistry(tmp_path)
    registry.create(name, wolt="pal", prompt="hello")
    registry.update(name, runtime={"kind": "tmux", "tmux_session_name": pane})
    _tmux("new-session", "-d", "-s", pane, "-x", "80", "-y", "24", "seq 200; exec cat")

    def give_up(*_):  # the socket has no read timeout: without this a silent server hangs the run
        raise TimeoutError("no answer from the terminal")

    before = signal.signal(signal.SIGALRM, give_up)
    signal.alarm(20)
    try:
        client = TestClient(server_app.app, base_url="http://localhost:7777")
        with client.websocket_connect(f"/tui?session={name}", headers={"host": "localhost:7777"}) as ws:
            seen = ""
            while "200" not in seen:
                seen += ws.receive_text()
            deadline = time.monotonic() + 5
            while _in_mode(pane) != "1" and time.monotonic() < deadline:
                ws.send_text(WHEEL_UP)
                time.sleep(0.1)
            assert _in_mode(pane) == "1"
            ws.send_text("typed-words")
            deadline = time.monotonic() + 5
            screen = lambda: _tmux("capture-pane", "-p", "-t", f"={pane}:")
            while "typed-words" not in screen() and time.monotonic() < deadline:
                time.sleep(0.05)
            assert _in_mode(pane) == "0" and "typed-words" in screen()
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)
        subprocess.run(["tmux", "kill-session", "-t", f"={pane}"], capture_output=True)
