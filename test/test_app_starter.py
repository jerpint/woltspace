"""The app starter and `new-app`, without npm: what is copied, what is refused, and what a failure leaves behind."""
import http.client
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STARTER = ROOT / "container" / "app-starter"

NPM = """#!/bin/sh
echo "$@" >> "$NPM_LOG"
[ "$1" = "$NPM_FAILS" ] && { echo "npm broke"; exit 1; }
[ "$1" = run ] && mkdir -p ../dist && echo built > ../dist/index.html
exit 0
"""


@pytest.fixture
def lodge(tmp_path):
    """A throwaway lodge with one wolt, and a stand-in for node and npm."""
    wolts, tools = tmp_path / "wolts", tmp_path / "tools"
    (wolts / "luna" / "wolt").mkdir(parents=True)
    (wolts / "luna" / "wolt" / "wolt.json").write_text('{"name": "luna"}')
    tools.mkdir()
    for name, text in {"npm": NPM, "node": '#!/bin/sh\necho "$NODE_SAYS"\n'}.items():
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)
    env = {"PATH": f"{tools}:/usr/bin:/bin", "HOME": str(tmp_path), "WOLTSPACE_WOLTS_DIR": str(wolts),
           "WOLTSPACE_WOLT_NAME": "luna", "NODE_SAYS": "v22.12.0", "NPM_LOG": str(tmp_path / "npm.log")}

    def new_app(*args, **more):
        return subprocess.run([sys.executable, str(ROOT / "container/bin/new-app"), *args], env=env | more,
                              capture_output=True, text=True)

    new_app.apps = wolts / "apps"
    new_app.log = tmp_path / "npm.log"
    return new_app


def test_it_makes_a_private_app_with_the_wolt_button(lodge):
    made = lodge("tea-log", "--title", "Tea log")
    assert made.returncode == 0, made.stderr
    app = lodge.apps / "tea-log"
    manifest = json.loads((app / "woltspace.json").read_text())
    assert (manifest["name"], manifest["keeper"], manifest["public"], manifest["wolt_button"]) == ("tea-log", "luna", False, True)
    assert 4000 <= manifest["port"] < 6000 and "$PORT" in manifest["start"]
    assert json.loads((app / "content.json").read_text())["title"] == "Tea log"
    assert "data/" in (app / ".gitignore").read_text() and not (app / "gitignore").exists()
    assert (app / "web/package-lock.json").read_bytes() == (STARTER / "web/package-lock.json").read_bytes()
    assert lodge.log.read_text().splitlines() == ["ci --no-audit --no-fund", "run build"]


def test_two_apps_get_two_ports(lodge):
    assert lodge("one-app").returncode == lodge("two-app").returncode == 0
    ports = {json.loads((lodge.apps / n / "woltspace.json").read_text())["port"] for n in ("one-app", "two-app")}
    assert len(ports) == 2


@pytest.mark.parametrize("step", ["ci", "run"])
def test_a_failed_install_leaves_nothing(lodge, step):
    failed = lodge("tea-log", NPM_FAILS=step)
    assert failed.returncode and "npm broke" in failed.stderr
    assert not (lodge.apps / "tea-log").exists()


def test_an_app_that_is_there_is_left_alone(lodge):
    (lodge.apps / "tea-log").mkdir(parents=True)
    (lodge.apps / "tea-log" / "mine.txt").write_text("mine")
    refused = lodge("tea-log")
    assert refused.returncode and "already there" in refused.stderr
    assert (lodge.apps / "tea-log" / "mine.txt").read_text() == "mine"


@pytest.mark.parametrize("name", ["../luna", "Tea", "a", "-tea", "tea-", "tea log", "tea.log"])
def test_a_bad_name_is_refused(lodge, name):
    assert lodge("--", name).returncode
    assert not lodge.apps.exists()


def test_an_unknown_keeper_is_refused(lodge):
    assert "no wolt called" in lodge("tea-log", "--keeper", "nobody").stderr


def test_outside_a_lodge_it_says_so(lodge, tmp_path):
    assert "no lodge at" in lodge("tea-log", WOLTSPACE_WOLTS_DIR=str(tmp_path / "nowhere")).stderr


@pytest.mark.parametrize("version, fine", [("v18.20.0", False), ("v20.18.9", False), ("v20.19.0", True), ("v21.7.0", False),
                                           ("v22.11.0", False), ("v24.8.0", True), ("", False)])
def test_the_node_version_is_checked_before_anything_is_made(lodge, version, fine):
    done = lodge("tea-log", NODE_SAYS=version)
    assert (done.returncode == 0) == fine and (lodge.apps / "tea-log").exists() == fine
    assert fine or "needs Node" in done.stderr


def test_versions_are_pinned_and_locked():
    package = json.loads((STARTER / "web/package.json").read_text())
    locked = json.loads((STARTER / "web/package-lock.json").read_text())["packages"]
    for name, version in (package["dependencies"] | package["devDependencies"]).items():
        assert version[0].isdigit() and locked[f"node_modules/{name}"]["version"] == version
    assert all(p.get("resolved", "").startswith("https://registry.npmjs.org/") for at, p in locked.items() if at)


@pytest.fixture
def server(tmp_path):
    """The starter's server, on a copy with a small build."""
    for name in ("server.py", "content.json"):
        (tmp_path / name).write_bytes((STARTER / name).read_bytes())
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "index.html").write_text("the app")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    run = subprocess.Popen([sys.executable, "server.py", "--port", str(port)], cwd=tmp_path, env={"PATH": os.environ["PATH"]})

    def ask(method, path, body=None, kind="application/json"):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request(method, path, body, {"Content-Type": kind} if body is not None else {})
        r = c.getresponse()
        return r.status, r.read()

    for _ in range(100):
        try:
            ask("GET", "/")
            break
        except OSError:
            time.sleep(0.05)
    ask.folder = tmp_path
    yield ask
    run.kill()
    run.wait()


def test_the_server_serves_the_build_and_nothing_else(server):
    assert server("GET", "/") == server("GET", "/list/content") == (200, b"the app")
    for path in ("/server.py", "/../server.py", "/%2e%2e/server.py", "/data/saved.json", "/api/other", "/__woltspace/button.js"):
        assert server("GET", path)[0] == 404, path


def test_the_server_saves_and_refuses(server):
    assert server("POST", "/api/save", json.dumps({"id": "content", "text": "Thé"}))[0] == 200
    assert json.loads(server("GET", "/api/data")[1])["saved"] == {"content": "Thé"}
    for body, kind in ((b'{"id":"content","text":"x"}', "text/plain"), (b'{"id":"nope","text":"x"}', "application/json"),
                       (b'{"id":["a"],"text":"x"}', "application/json"), (b"[]", "application/json"), (b"{", "application/json"),
                       (json.dumps({"id": "content", "text": "x" * 20_001}), "application/json"),
                       (b'{"id":"content","text":5}', "application/json")):
        assert server("POST", "/api/save", body, kind)[0] == 400, body[:40]
    assert json.loads((server.folder / "data/saved.json").read_text()) == {"content": "Thé"}
