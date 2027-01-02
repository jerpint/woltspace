"""How long the lodge waits for an app behind its proxy: a slow answer and a quiet stream get
through, an app that never answers does not hold a request for ever.

Every test runs the lodge's real proxy against a real loopback app.
"""

import socket
import sys
import time
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread

import httpx
import pytest
import uvicorn
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container" / "lib"))

import apps  # noqa: E402
import server.app as server_app  # noqa: E402

LIMIT = 0.3  # stands in for a wait limit, so no test waits for a real one
PAUSE = 0.9  # how long the app keeps quiet: well past LIMIT
HOST = {"host": "demo.localhost:7777"}


@pytest.fixture
def slow_app(monkeypatch):
    """The app `demo`. A client made without a timeout gets LIMIT, where httpx itself has 5 seconds."""
    stop, caller_gone = Event(), Event()
    clients = []

    class App(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/never":
                stop.wait(10)
                return
            if self.path == "/slow":
                time.sleep(PAUSE)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"first ")
            if self.path == "/quiet":
                time.sleep(PAUSE)
                self.wfile.write(b"second")
            if self.path == "/open":  # say nothing more, and notice when the lodge hangs up
                self.connection.settimeout(10)
                if self.connection.recv(1) == b"":
                    caller_gone.set()

        def log_message(self, *args):
            pass

    class Client(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            clients.append(self)

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), App)
    upstream.daemon_threads = True
    upstream.caller_gone, upstream.clients = caller_gone, clients
    Thread(target=upstream.serve_forever, daemon=True).start()
    monkeypatch.setattr(apps, "running_app", lambda name: {"name": name, "port": upstream.server_port})
    monkeypatch.setattr(server_app, "_app_ports", {})
    monkeypatch.setattr(server_app.httpx, "AsyncClient", partial(Client, trust_env=False, timeout=LIMIT))
    try:
        yield upstream
    finally:
        stop.set()
        upstream.shutdown()
        upstream.server_close()


@pytest.fixture
def short_limit(monkeypatch):
    monkeypatch.setattr(server_app, "_APP_PROXY_TIMEOUT", httpx.Timeout(LIMIT), raising=False)


def test_a_slow_answer_gets_through(slow_app):
    response = TestClient(server_app.app).get("/slow", headers=HOST)
    assert (response.status_code, response.text) == (200, "first ")


def test_a_quiet_stream_is_not_cut(slow_app, short_limit):
    response = TestClient(server_app.app).get("/quiet", headers=HOST)
    assert (response.status_code, response.text) == (200, "first second")


def test_an_app_that_never_answers_is_a_plain_504(slow_app, short_limit):
    response = TestClient(server_app.app).get("/never", headers=HOST)
    assert (response.status_code, response.text) == (504, "<h1>App 'demo' took too long to answer</h1>")


@pytest.mark.parametrize("running, status", [(True, 504), (False, 502)])
def test_a_failed_request_leaves_no_client_open(slow_app, short_limit, running, status):
    if not running:
        slow_app.shutdown()
        slow_app.server_close()
    assert TestClient(server_app.app).get("/never", headers=HOST).status_code == status
    assert [client.is_closed for client in slow_app.clients] == [True]


def test_a_quiet_stream_ends_when_its_reader_leaves(slow_app, short_limit):
    """No limit cuts a quiet stream, so the reader's going must."""
    lodge = uvicorn.Server(uvicorn.Config(server_app.app, host="127.0.0.1", port=0, log_level="warning", lifespan="off"))
    thread = Thread(target=lodge.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not lodge.started and time.monotonic() < deadline:
            time.sleep(0.01)
        with socket.create_connection(lodge.servers[0].sockets[0].getsockname(), timeout=10) as reader:
            reader.sendall(b"GET /open HTTP/1.1\r\nHost: demo.localhost:7777\r\n\r\n")
            received = b""
            while b"first" not in received:
                chunk = reader.recv(4096)
                assert chunk, received
                received += chunk
            assert not slow_app.caller_gone.wait(PAUSE)  # quiet, but still being read
        assert slow_app.caller_gone.wait(5)
    finally:
        lodge.should_exit = True
        thread.join(10)
