"""The lodge's access log keeps the address of each request up to its `?` and nothing after it."""

import logging
import threading
import time
import urllib.request

import uvicorn

from server import access_log


def test_the_access_line_of_a_real_request_has_no_query(caplog):
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    access_log.install()
    access_log.install()  # asked twice, it is there once
    log = logging.getLogger("uvicorn.access")
    assert sum(isinstance(f, access_log.NoQuery) for f in log.filters) == 1
    # uvicorn sets its loggers up again as it starts: the filter has to outlive that, as it does in the lodge.
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="info"))
    lines = []
    handler = logging.Handler()
    handler.emit = lambda record: lines.append(record.getMessage())
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not srv.started:
        assert time.monotonic() < deadline and thread.is_alive()
        time.sleep(0.02)
    log.addHandler(handler)
    try:
        port = srv.servers[0].sockets[0].getsockname()[1]
        for path in ("/api/files?text=my%20own%20words&quote=what%20I%20picked", "/plain", "/a?b?c"):
            assert urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5).read() == b"ok"
    finally:
        srv.should_exit = True
        thread.join(5)
        log.removeHandler(handler)
    asked = [line.split('"')[1] for line in lines]
    assert asked == ["GET /api/files HTTP/1.1", "GET /plain HTTP/1.1", "GET /a HTTP/1.1"]
    assert not any("words" in line or "picked" in line or "?" in line for line in lines)


def test_only_an_address_is_cut_and_the_lodge_installs_the_filter():
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                               ("127.0.0.1:1", "POST", "/api/voice?screen=%7B%22quote%22%3A%22mine%22%7D", "1.1", 200), None)
    assert access_log.NoQuery().filter(record) and record.getMessage() == '127.0.0.1:1 - "POST /api/voice HTTP/1.1" 200'
    other = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, "%s asked what? %d", ("who?", 3), None)
    assert access_log.NoQuery().filter(other) and other.getMessage() == "who? asked what? 3"
    from pathlib import Path
    source = (Path(access_log.__file__).parent / "app.py").read_text()
    assert "access_log.install()" in source
