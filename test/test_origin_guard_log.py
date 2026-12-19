"""The lodge logs a refused untrusted Host, rate-limited per Host."""

import sys
from pathlib import Path

from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container" / "lib"))

import server.app as server_app


def _client() -> TestClient:
    return TestClient(server_app.app, base_url="http://localhost:7777")


def test_a_refused_host_is_logged_with_its_tunnel_headers(caplog, monkeypatch):
    monkeypatch.setattr(server_app, "_refused_hosts", {})
    with caplog.at_level("WARNING", logger="woltspace.origin_guard"):
        response = _client().get(
            "/sessions",
            headers={"host": "stray.trycloudflare.com", "cf-ray": "8f00aa-YYZ", "cf-connecting-ip": "203.0.113.9"},
        )

    assert response.status_code == 403
    [record] = [r for r in caplog.records if r.name == "woltspace.origin_guard"]
    message = record.getMessage()
    assert "'stray.trycloudflare.com'" in message and "'/sessions'" in message
    assert "'8f00aa-YYZ'" in message and "'203.0.113.9'" in message


def test_a_refused_host_logs_once_then_a_count_per_minute(caplog, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(server_app, "_refused_hosts", {})
    monkeypatch.setattr(server_app.time, "monotonic", lambda: clock[0])
    client = _client()

    def knock(host="scan.example"):
        assert client.get("/sessions", headers={"host": host}).status_code == 403

    with caplog.at_level("WARNING", logger="woltspace.origin_guard"):
        for _ in range(5):
            knock()
        clock[0] += 61
        knock()
        knock("other.example")

    lines = [r.getMessage() for r in caplog.records if r.name == "woltspace.origin_guard"]
    assert len(lines) == 3
    assert "'scan.example'" in lines[0] and "0 more since last line" in lines[0]
    assert "'scan.example'" in lines[1] and "5 more since last line" in lines[1]
    assert "'other.example'" in lines[2]


def test_a_full_host_table_still_names_new_hosts_and_forgets_quiet_ones(caplog, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(server_app, "_refused_hosts", {})
    monkeypatch.setattr(server_app, "_REFUSED_HOSTS_MAX", 2)
    monkeypatch.setattr(server_app.time, "monotonic", lambda: clock[0])
    client = _client()

    def knock(host):
        assert client.get("/sessions", headers={"host": host}).status_code == 403

    with caplog.at_level("WARNING", logger="woltspace.origin_guard"):
        knock("a.example")
        knock("b.example")
        knock("c.example")  # table full: shared bucket, but the line names c
        clock[0] += 3601
        knock("d.example")  # a and b are quiet for an hour: dropped, d gets its own entry

    lines = [r.getMessage() for r in caplog.records if r.name == "woltspace.origin_guard"]
    assert len(lines) == 4
    assert "'c.example'" in lines[2]
    assert "'d.example'" in lines[3]
    assert "d.example" in server_app._refused_hosts and "a.example" not in server_app._refused_hosts
