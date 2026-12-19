"""File-serving routes keep reads contained inside their root directories."""

import sys
from pathlib import Path

from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container" / "lib"))

import server.app as server_app


def _client() -> TestClient:
    return TestClient(server_app.app, base_url="http://localhost:7777")


def _setup_stopped_app(tmp_path: Path, monkeypatch, *, with_dist: bool = False) -> tuple[Path, Path]:
    apps_root = tmp_path / "apps"
    app_root = apps_root / "demo"
    app_root.mkdir(parents=True)
    sibling = apps_root / "demo-secret"
    sibling.mkdir(parents=True)
    (sibling / "index.html").write_text("SIBLING_SECRET")

    (app_root / ".env").write_text("DOTENV_SECRET")
    (app_root / ".git").mkdir()
    (app_root / ".git" / "config").write_text("GIT_CONFIG_SECRET")
    (app_root / "sub").mkdir()
    (app_root / "sub" / ".env").write_text("SUB_DOTENV_SECRET")
    (app_root / "index.html").write_text("<h1>demo root</h1>")

    outside = tmp_path / "outside.txt"
    outside.write_text("OUTSIDE_SECRET")

    (app_root / "link-env").symlink_to(app_root / ".env")
    (app_root / "link-out").symlink_to(outside)
    (app_root / "link-sibling").symlink_to(sibling / "index.html")

    if with_dist:
        dist = app_root / "dist"
        dist.mkdir()
        (dist / "index.html").write_text("<h1>demo dist</h1>")
        (dist / ".env").write_text("DIST_DOTENV_SECRET")
        (dist / "link-out").symlink_to(outside)

    monkeypatch.setattr(server_app, "app_dir", lambda name: apps_root / name)
    monkeypatch.setattr(server_app, "running_apps", lambda: [])
    return app_root, sibling


def test_stopped_app_refuses_dotfiles(tmp_path, monkeypatch):
    _setup_stopped_app(tmp_path, monkeypatch)
    client = _client()
    for rel, secret in (
        (".env", "DOTENV_SECRET"),
        (".git/config", "GIT_CONFIG_SECRET"),
        ("sub/.env", "SUB_DOTENV_SECRET"),
    ):
        resp = client.get(f"/app/demo/{rel}")
        assert resp.status_code == 404, rel
        assert secret not in resp.text


def test_stopped_app_refuses_symlink_to_dotfile(tmp_path, monkeypatch):
    _setup_stopped_app(tmp_path, monkeypatch)
    resp = _client().get("/app/demo/link-env")
    assert resp.status_code == 404
    assert "DOTENV_SECRET" not in resp.text


def test_stopped_app_refuses_symlink_outside_app_dir(tmp_path, monkeypatch):
    _setup_stopped_app(tmp_path, monkeypatch)
    resp = _client().get("/app/demo/link-out")
    assert resp.status_code == 404
    assert "OUTSIDE_SECRET" not in resp.text


def test_stopped_app_refuses_sibling_prefix_escape(tmp_path, monkeypatch):
    _setup_stopped_app(tmp_path, monkeypatch)
    client = _client()
    resp_link = client.get("/app/demo/link-sibling")
    assert resp_link.status_code == 404
    assert "SIBLING_SECRET" not in resp_link.text

    resp_dotdot = client.get("/app/demo/..%2Fdemo-secret%2Findex.html")
    assert resp_dotdot.status_code == 404
    assert "SIBLING_SECRET" not in resp_dotdot.text


def test_stopped_app_serves_root_and_dist_index(tmp_path, monkeypatch):
    _setup_stopped_app(tmp_path, monkeypatch, with_dist=False)
    resp = _client().get("/app/demo/")
    assert resp.status_code == 200
    assert "demo root" in resp.text

    _setup_stopped_app(tmp_path / "d2", monkeypatch, with_dist=True)
    resp_dist = _client().get("/app/demo/")
    assert resp_dist.status_code == 200
    assert "demo dist" in resp_dist.text
    assert _client().get("/app/demo/.env").status_code == 404
    assert _client().get("/app/demo/link-out").status_code == 404


def test_platform_file_refuses_outside_symlink_and_dotfile(tmp_path, monkeypatch):
    public_dir = tmp_path / "public"
    public_dir.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("PLATFORM_OUTSIDE_SECRET")
    (public_dir / "leak.txt").symlink_to(outside)
    (public_dir / ".hidden").write_text("PLATFORM_DOT_SECRET")
    (public_dir / "ok.txt").write_text("public-ok")

    monkeypatch.setattr(server_app, "PUBLIC_DIR", public_dir)
    monkeypatch.setattr(server_app, "SITE_DIR", tmp_path / "empty-site")
    client = _client()

    resp_link = client.get("/leak.txt")
    assert resp_link.status_code == 404
    assert "PLATFORM_OUTSIDE_SECRET" not in resp_link.text

    resp_dot = client.get("/.hidden")
    assert resp_dot.status_code == 404
    assert "PLATFORM_DOT_SECRET" not in resp_dot.text

    resp_ok = client.get("/ok.txt")
    assert resp_ok.status_code == 200
    assert resp_ok.text == "public-ok"


def test_symlink_loop_is_not_found_not_an_error(tmp_path, monkeypatch):
    public_dir = tmp_path / "public"
    public_dir.mkdir()
    (public_dir / "loop-a").symlink_to(public_dir / "loop-b")
    (public_dir / "loop-b").symlink_to(public_dir / "loop-a")

    monkeypatch.setattr(server_app, "PUBLIC_DIR", public_dir)
    monkeypatch.setattr(server_app, "SITE_DIR", tmp_path / "empty-site")

    assert _client().get("/loop-a").status_code == 404


def test_memory_read_refuses_sibling_prefix_and_outside_symlink(tmp_path, monkeypatch):
    wolt_dir = tmp_path / "wolt-a"
    mem_dir = wolt_dir / "wolt" / "memory"
    mem_dir.mkdir(parents=True)
    (mem_dir / "notes.md").write_text("normal memory")
    (mem_dir / "subdir").mkdir()

    sibling = wolt_dir / "wolt" / "memory-secret"
    sibling.mkdir(parents=True)
    (sibling / "notes.md").write_text("SIBLING_MEMORY_SECRET")

    outside = tmp_path / "outside.md"
    outside.write_text("OUTSIDE_MEMORY_SECRET")
    (mem_dir / "escape.md").symlink_to(outside)

    monkeypatch.setattr(server_app, "WOLT_DIR", wolt_dir)
    client = _client()

    resp_sib = client.post("/memory/read", json={"path": "../memory-secret/notes.md"})
    assert resp_sib.status_code == 403
    assert "SIBLING_MEMORY_SECRET" not in resp_sib.text

    resp_link = client.post("/memory/read", json={"path": "escape.md"})
    assert resp_link.status_code == 403
    assert "OUTSIDE_MEMORY_SECRET" not in resp_link.text

    resp_dir = client.post("/memory/read", json={"path": "subdir"})
    assert resp_dir.status_code == 404

    resp_ok = client.post("/memory/read", json={"path": "notes.md"})
    assert resp_ok.status_code == 200
    assert resp_ok.json() == {"path": "notes.md", "content": "normal memory"}


def test_wolt_site_refuses_index_symlink_outside_site(tmp_path, monkeypatch):
    wolts_dir = tmp_path / "wolts"
    sdir = wolts_dir / "wolt-a" / "wolt" / "site"
    sdir.mkdir(parents=True)
    outside = tmp_path / "secret.html"
    outside.write_text("SITE_OUTSIDE_SECRET")
    (sdir / "index.html").symlink_to(outside)

    monkeypatch.setattr(server_app, "WOLTS_DIR", wolts_dir)
    monkeypatch.setattr(server_app, "site_dir", lambda name: wolts_dir / name / "wolt" / "site")

    resp = _client().get("/wolt/wolt-a/site/")
    assert resp.status_code == 404
    assert "SITE_OUTSIDE_SECRET" not in resp.text
