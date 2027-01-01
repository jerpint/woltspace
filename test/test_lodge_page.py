"""The Lodge page: a bundled connector that runs with nothing set, and the lodge passing its page on."""

import asyncio
import getpass
import http.server
import json
import re
import shutil
import socket
import sys
import tempfile
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "container" / "lib"))
sys.path.insert(0, str(ROOT))

import connector_registry  # noqa: E402
from woltspace import channels  # noqa: E402
from woltspace.layout import RuntimeLayout  # noqa: E402


@pytest.fixture
def layout(tmp_path):
    return RuntimeLayout(wolts_dir=tmp_path / "wolts", install_root=ROOT, host="127.0.0.1", port=7799, isolation="host")


@pytest.fixture
def phone(tmp_path):
    """The bundled connector's folder with a built page in it, as a release has it."""
    def make(built=True):
        folder = tmp_path / ("built" if built else "bare") / "phone"
        shutil.copytree(ROOT / "container" / "connectors" / "phone", folder, ignore=shutil.ignore_patterns("dist", "__pycache__"))
        if built:
            (folder / "dist").mkdir()
            (folder / "dist" / "index.html").write_text("<p>the page</p>")
        return channels.FolderConnector(connector_registry.load_folder(folder, bundled=True))
    return make


def write_config(layout, payload):
    layout.platform_state.mkdir(parents=True, exist_ok=True)
    (layout.platform_state / "config.json").write_text(json.dumps(payload))


class TestRunsWithNothingSet:
    def test_it_is_planned_with_no_settings_and_the_computers_user_as_owner(self, layout, phone):
        plan = phone().plan(layout, {})
        assert plan.enabled is True
        assert plan.owners == (getpass.getuser(),)
        assert plan.command[-1] == "phone_connector.py"
        assert set(plan.env) >= {"WOLTSPACE_CONNECTOR_SOCKET", "WOLTSPACE_CONNECTOR_DATA", "WOLTSPACE_CONNECTOR_OWNERS"}

    def test_the_data_root_can_switch_it_off(self, layout, phone):
        write_config(layout, {"channels": {"phone": {"enabled": False}}})
        assert phone().plan(layout, {}).enabled is False

    def test_an_owner_the_lodge_wrote_down_is_kept(self, layout, phone):
        write_config(layout, {"channels": {"phone": {"owners": ["robin"]}}})
        assert phone().plan(layout, {}).owners == ("robin",)

    def test_settings_left_by_an_earlier_side_install_do_not_stop_it(self, layout, phone):
        write_config(layout, {"channels": {"phone": {"enabled": True, "owners": ["robin"], "port": "4493",
                                                      "dist": "/gone/dist", "app_port": 4392}}})
        plan = phone().plan(layout, {})
        assert plan.enabled is True
        assert "LODGE_PHONE_PORT" not in plan.env and "LODGE_PHONE_DIST" not in plan.env

    def test_without_its_built_page_it_stays_off_and_says_how_to_build_it(self, layout, phone):
        plan = phone(built=False).plan(layout, {})
        assert plan.enabled is False
        assert "dist/index.html is missing" in plan.detail and "npm run build" in plan.remedy

    def test_the_shipped_manifest_asks_for_the_page(self):
        spec = channels._registry().spec("phone")
        assert spec.default_enabled is True and spec.needs == ("dist/index.html",) and spec.manifest.secrets == ()

    def test_a_folder_may_only_need_its_own_files(self, tmp_path):
        for bad in ("../secrets", "/etc/passwd"):
            folder = tmp_path / bad.strip("./").replace("/", "-")
            folder.mkdir()
            (folder / "connector.json").write_text(json.dumps({
                "name": folder.name, "protocol": 1, "command": ["{python}", "a.py"], "needs": [bad],
                "route": [["chat_id", "[0-9]+"]]}))
            with pytest.raises(connector_registry.ManifestError):
                connector_registry.load_folder(folder, bundled=True)

    def test_telegram_still_needs_switching_on(self, layout):
        assert channels.TelegramConnector().plan(layout, {}).enabled is False

    def test_a_local_folder_cannot_switch_itself_on(self, tmp_path):
        folder = tmp_path / ".space" / "connectors" / "pushy"
        folder.mkdir(parents=True)
        (folder / "connector.json").write_text(json.dumps({
            "name": "pushy", "protocol": 1, "command": ["{python}", "pushy.py"], "default_enabled": True,
            "route": [["chat_id", "[0-9]+"]]}))
        spec = connector_registry.load_folder(folder, bundled=False)
        assert spec.default_enabled is False

    def test_a_bundled_one_needs_the_real_value(self, tmp_path):
        folder = tmp_path / "almost"
        folder.mkdir()
        (folder / "connector.json").write_text(json.dumps({
            "name": "almost", "protocol": 1, "command": ["{python}", "a.py"], "default_enabled": "yes",
            "route": [["chat_id", "[0-9]+"]]}))
        assert connector_registry.load_folder(folder, bundled=True).default_enabled is False


class Echo(http.server.BaseHTTPRequestHandler):
    """Stands where the Lodge page's program is: says back what it was asked."""

    def log_message(self, *a):
        pass

    def address_string(self):
        return "test"

    def reply(self):
        length = int(self.headers.get("Content-Length") or 0)
        got = self.rfile.read(length) if length else b""
        body = json.dumps({"method": self.command, "path": self.path, "body": got.decode(),
                           "headers": {k.lower(): v for k, v in self.headers.items()}}).encode()
        self.send_response(201 if self.command == "POST" else 200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", "sandbox")
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = reply


class UnixServer(http.server.ThreadingHTTPServer):
    address_family = socket.AF_UNIX
    daemon_threads = True

    def server_bind(self):
        self.socket.bind(self.server_address)
        self.server_name, self.server_port = "test", 0


@pytest.fixture
def page_socket():
    # A short path: a socket file's name has a small limit, and pytest's tmp_path can pass it.
    with tempfile.TemporaryDirectory(prefix="lp", dir="/tmp") as folder:
        at = Path(folder) / "p.sock"
        server = UnixServer(str(at), Echo)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield at
        server.shutdown()
        server.server_close()


class Asked:
    """As much of a request as forward() reads."""

    def __init__(self, method="GET", path="/", query="", headers=None, body=b""):
        self.method = method
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.url = type("U", (), {"path": path, "query": query})()
        self._body = body

    async def stream(self):
        yield self._body


async def answer(response):
    return b"".join([chunk async for chunk in response.body_iterator])


class TestPassingThePageOn:
    def lodge_page(self):
        from server import lodge_page
        return lodge_page

    def test_which_addresses_are_the_pages(self):
        lp = self.lodge_page()
        for path in ("/", "/sw.js", "/assets/index-abc.js", "/files/k.png", "/voice/k.webm", "/manifest.webmanifest"):
            assert lp.serves(path), path
        # every icon the app's manifest names reaches the page, or installing it shows a blank icon
        manifest = json.loads((ROOT / "lodge/public/manifest.webmanifest").read_text())
        for icon in manifest["icons"]:
            assert lp.serves("/" + icon["src"].split("?")[0]), icon["src"]
            assert (ROOT / "lodge/public" / icon["src"].split("?")[0]).is_file(), icon["src"]
        for path in ("/settings", "/wolt/x/site/", "/static/style.css", "/assetsX", "/tui", "/classic"):
            assert not lp.serves(path), path

    def test_running_means_a_socket_file_is_there(self, page_socket, tmp_path):
        lp = self.lodge_page()
        assert lp.running(page_socket) is True
        assert lp.running(tmp_path / "none.sock") is False
        plain = tmp_path / "plain.sock"
        plain.write_text("not a socket")
        assert lp.running(plain) is False

    def test_a_read_goes_through_with_only_what_the_page_needs_to_know(self, page_socket):
        lp = self.lodge_page()
        asked = Asked(path="/api/state", query="after=3", headers={
            "Host": "localhost:7777", "Sec-Fetch-Site": "same-origin", "Cookie": "CF_Authorization=secret",
            "Authorization": "Bearer secret", "Cf-Access-Jwt-Assertion": "secret", "X-Forwarded-For": "203.0.113.9"})
        response = asyncio.run(self._forward(lp, asked, page_socket))
        seen = json.loads(response[1])
        assert response[0] == 200
        assert seen["path"] == "/api/state?after=3"
        assert seen["headers"]["host"] == "localhost:7777"
        assert seen["headers"]["sec-fetch-site"] == "same-origin"
        for kept_back in ("cookie", "authorization", "cf-access-jwt-assertion", "x-forwarded-for"):
            assert kept_back not in seen["headers"]
        assert response[2]["content-security-policy"] == "sandbox"

    def test_a_change_carries_its_body_and_where_it_came_from(self, page_socket):
        lp = self.lodge_page()
        body = json.dumps({"text": "hello"}).encode()
        asked = Asked("POST", "/api/messages", headers={
            "Host": "localhost:7777", "Origin": "http://localhost:7777", "Sec-Fetch-Site": "same-origin",
            "Content-Type": "application/json", "Content-Length": str(len(body))}, body=body)
        status, raw, _ = asyncio.run(self._forward(lp, asked, page_socket))
        seen = json.loads(raw)
        assert status == 201
        assert seen["method"] == "POST" and json.loads(seen["body"]) == {"text": "hello"}
        assert seen["headers"]["origin"] == "http://localhost:7777"

    def test_too_much_is_refused_before_it_is_read(self, page_socket):
        lp = self.lodge_page()
        asked = Asked("POST", "/api/files", headers={"Content-Length": str(lp.MAX_BODY + 1)})
        status, _, _ = asyncio.run(self._forward(lp, asked, page_socket))
        assert status == 413

    def test_a_body_with_no_length_said_is_refused_not_passed_on_empty(self, page_socket):
        lp = self.lodge_page()
        for headers in ({}, {"Transfer-Encoding": "chunked"}):
            asked = Asked("POST", "/api/messages", headers=headers, body=b'{"text": "hello"}')
            assert asyncio.run(self._forward(lp, asked, page_socket))[0] == 411
        chunked_read = Asked("GET", "/api/state", headers={"Transfer-Encoding": "chunked"})
        assert asyncio.run(self._forward(lp, chunked_read, page_socket))[0] == 411
        for bad in ("-1", "many"):
            asked = Asked("POST", "/api/messages", headers={"Content-Length": bad})
            assert asyncio.run(self._forward(lp, asked, page_socket))[0] == 400

    def test_no_program_behind_the_socket_is_a_plain_502(self, tmp_path):
        lp = self.lodge_page()
        status, raw, _ = asyncio.run(self._forward(lp, Asked(), tmp_path / "none.sock"))
        assert status == 502 and b"not answering" in raw

    @staticmethod
    async def _forward(lp, asked, at):
        response = await lp.forward(asked, at)
        if hasattr(response, "body_iterator"):
            return response.status_code, await answer(response), {k.lower(): v for k, v in response.headers.items()}
        return response.status_code, response.body, dict(response.headers)


class TestThePagesCallsAreWrittenDown:
    """lodge/CALLS.md is the whole of what joins the page to a backend; it stays true."""

    ROOT = Path(__file__).resolve().parent.parent

    def listed(self):
        text = (self.ROOT / "lodge" / "CALLS.md").read_text()
        rest, room = text.split("## Only in a shared room")
        lodge, server = rest.split("## Answered by the lodge's own server")
        return [set(re.findall(r"`(/api/[a-z/_-]+)`", part)) for part in (lodge, server, room)]

    def test_every_call_the_page_makes_is_listed(self):
        lodge, server, room = self.listed()
        made = set()
        for source in (self.ROOT / "lodge" / "src").rglob("*.ts*"):
            made |= set(re.findall(r"""["`(](/api/[a-z/_-]+)""", source.read_text()))
        made = {call for call in made if not call.endswith("/")}  # `/api/sessions/${what}`: talk and new, both listed
        assert made - lodge - server - room == set()

    def test_every_call_the_lodge_answers_is_listed_and_nothing_else(self):
        lodge, server, room = self.listed()
        source = (self.ROOT / "container" / "connectors" / "phone" / "phone_connector.py").read_text()
        answered = set(re.findall(r'"(/api/[a-z/_-]+)"', source))
        assert answered == lodge
        assert not (room | server) & answered
        declared = (self.ROOT / "server" / "app.py").read_text()
        assert server and all(f'("{call}"' in declared for call in server)  # a route of the lodge's, any method


def test_a_shadowed_local_folder_is_reported_once_a_process(tmp_path, caplog):
    import connector_registry as registry
    bundled, wolts = tmp_path / "bundled", tmp_path / "wolts"
    for root in (bundled, wolts / ".space" / "connectors"):
        (root / "echo").mkdir(parents=True)
        (root / "echo" / "connector.json").write_text(json.dumps(
            {"name": "echo", "title": "Echo", "protocol": 1, "command": ["{python}", "e.py"],
             "capabilities": ["text"], "route": [["room", "[a-z0-9]+"]]}))
    with caplog.at_level("WARNING"):
        for _ in range(3):
            assert list(registry.folders(wolts, bundled)) == ["echo"]
    assert sum("is ignored: a bundled one has that name" in r.getMessage() for r in caplog.records) == 1


class TestRootFallbackAndRemovedClassicPages:
    def test_root_and_view_query_forward_when_lodge_page_running(self, monkeypatch):
        from starlette.responses import PlainTextResponse
        from starlette.testclient import TestClient
        from server import app as server_app, lodge_page

        seen = []

        async def fake_forward(request):
            seen.append((request.url.path, request.url.query))
            return PlainTextResponse("lodge-ok")

        monkeypatch.setattr(lodge_page, "running", lambda socket=None: True)
        monkeypatch.setattr(lodge_page, "forward", fake_forward)
        client = TestClient(server_app.app, base_url="http://localhost:7777")

        for url in ("/", "/?view=wolts"):
            r = client.get(url)
            assert r.status_code == 200 and r.text == "lodge-ok"
        assert seen == [("/", ""), ("/", "view=wolts")]

    def test_root_and_view_query_render_lodge_off_when_stopped(self, monkeypatch):
        from starlette.testclient import TestClient
        from server import app as server_app, lodge_page

        monkeypatch.setattr(lodge_page, "running", lambda socket=None: False)
        client = TestClient(server_app.app, base_url="http://localhost:7777")

        for url in ("/", "/?view=wolts"):
            r = client.get(url)
            assert r.status_code == 200
            assert r.headers.get("cache-control") == "no-store"
            assert "The Lodge app is off" in r.text
            assert 'href="/tui"' in r.text

    def test_deleted_classic_routes_return_404_and_tui_drops_wolt_back(self, monkeypatch):
        from starlette.testclient import TestClient
        from server import app as server_app, lodge_page

        monkeypatch.setattr(lodge_page, "running", lambda socket=None: False)
        client = TestClient(server_app.app, base_url="http://localhost:7777")

        for path in ("/classic", "/terminal", "/settings", "/connectors",
                     "/teams", "/inbox", "/wolves", "/a/demo", "/w/demo"):
            assert client.get(path).status_code == 404, path

        tui = client.get("/tui")
        assert tui.status_code == 200
        assert 'id="wolt-back"' not in tui.text
