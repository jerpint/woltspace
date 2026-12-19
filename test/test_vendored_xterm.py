"""The terminal pages load xterm from the app itself, never from a CDN."""

from pathlib import Path

import pytest
from starlette.testclient import TestClient

import server.app as server_app

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def client():
    return TestClient(server_app.app, base_url="http://localhost:7777")


@pytest.mark.parametrize("name,kind", [
    ("xterm.css", "text/css"),
    ("xterm.js", "javascript"),
    ("addon-fit.js", "javascript"),
    ("addon-web-links.js", "javascript"),
])
def test_vendored_assets_are_served(client, name, kind):
    r = client.get(f"/static/vendor/xterm/{name}")
    assert r.status_code == 200
    assert kind in r.headers["content-type"]


def test_no_cdn_references_in_pages_or_static():
    hits = [
        str(p.relative_to(ROOT))
        for d in ("templates", "public")
        for p in (ROOT / d).rglob("*")
        if p.is_file() and b"cdn.jsdelivr.net" in p.read_bytes()
    ]
    assert hits == []
