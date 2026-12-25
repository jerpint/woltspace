"""Tests for doctor Tailscale Funnel & WOLTSPACE_ALLOWED_HOSTS checks."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
for p in (str(REPO_ROOT), str(REPO_ROOT / "src"), str(REPO_ROOT / "container" / "lib")):
    if p not in sys.path:
        sys.path.insert(0, p)

from woltspace import doctor  # noqa: E402
from woltspace.layout import RuntimeLayout  # noqa: E402


def _layout(tmp_path: Path, port: int = 7777) -> RuntimeLayout:
    wolts = tmp_path / "wolts"
    wolts.mkdir(exist_ok=True)
    return RuntimeLayout(wolts_dir=wolts, install_root=REPO_ROOT, port=port)


def _make_fake_tailscale(tmp_path: Path, body: str) -> Path:
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir(exist_ok=True)
    ts = bin_dir / "tailscale"
    ts.write_text("#!/bin/sh\n" + body + "\n")
    ts.chmod(0o755)
    return bin_dir


def _enable_access(layout: RuntimeLayout) -> None:
    (layout.wolts_dir / "woltspace.json").write_text(json.dumps({
        "access": {
            "team_domain": "example-team.cloudflareaccess.com",
            "lodge_aud": "lodge-aud-0123456789",
            "owner_email": "owner@example.com",
        }
    }))


def test_doctor_warns_not_fail_when_lodge_is_funnelled_and_doctor_ok_stays_true(tmp_path, monkeypatch):
    layout = _layout(tmp_path, port=7777)
    _enable_access(layout)
    payload = json.dumps({
        "AllowFunnel": {"box.tail0000.ts.net:443": True},
        "Web": {"box.tail0000.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:7777"}}}},
    })
    fake_bin = _make_fake_tailscale(tmp_path, f"printf '%s' '{payload}'")
    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    check = doctor.remote_access_check(layout)
    assert check is not None
    assert check.status == "warn"
    assert check.detail.startswith("the lodge is public")
    assert doctor.doctor_ok([check]) is True


def test_doctor_warns_not_fail_when_lodge_is_funnelled_in_foreground(tmp_path, monkeypatch):
    layout = _layout(tmp_path, port=7777)
    _enable_access(layout)
    payload = json.dumps({
        "Foreground": {
            "sess-abc123": {
                "AllowFunnel": {"box.tail0000.ts.net:443": True},
                "Web": {"box.tail0000.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:7777"}}}},
            }
        }
    })
    fake_bin = _make_fake_tailscale(tmp_path, f"printf '%s' '{payload}'")
    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    check = doctor.remote_access_check(layout)
    assert check is not None
    assert check.status == "warn"
    assert check.detail.startswith("the lodge is public")
    assert doctor.doctor_ok([check]) is True


def test_doctor_ignores_funnel_for_other_service_port(tmp_path, monkeypatch):
    layout = _layout(tmp_path, port=7777)
    _enable_access(layout)
    payload = json.dumps({
        "AllowFunnel": {"box.tail0000.ts.net:443": True},
        "Web": {"box.tail0000.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:9999"}}}},
    })
    fake_bin = _make_fake_tailscale(tmp_path, f"printf '%s' '{payload}'")
    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    check = doctor.remote_access_check(layout)
    assert check is not None
    assert check.status == "pass"


def test_doctor_warns_not_pass_when_allowed_hosts_set_and_tailscale_fails(tmp_path, monkeypatch):
    layout = _layout(tmp_path)
    _enable_access(layout)
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", "box.tail0000.ts.net")
    fake_bin = _make_fake_tailscale(tmp_path, "echo 'not running' >&2; exit 1")
    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    check = doctor.remote_access_check(layout)
    assert check is not None
    assert check.status == "warn"
    assert "tailscale" in check.detail.lower()


def test_doctor_warns_not_pass_when_allowed_hosts_set_and_tailscale_hangs(tmp_path, monkeypatch):
    layout = _layout(tmp_path)
    _enable_access(layout)
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", "box.tail0000.ts.net")
    fake_bin = _make_fake_tailscale(tmp_path, "sleep 10")
    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    monkeypatch.setattr(doctor, "_TAILSCALE_TIMEOUT_S", 0.2)
    check = doctor.remote_access_check(layout)
    assert check is not None
    assert check.status == "warn"
    assert "tailscale" in check.detail.lower()


def test_doctor_warns_when_allowed_hosts_set_but_tailscale_missing(tmp_path, monkeypatch):
    layout = _layout(tmp_path)
    _enable_access(layout)
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", "box.tail0000.ts.net")
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: None)
    check = doctor.remote_access_check(layout)
    assert check is not None
    assert check.status == "warn"
    assert "tailscale" in check.detail.lower()


def test_doctor_silent_on_tailscale_failure_when_allowed_hosts_empty(tmp_path, monkeypatch):
    layout = _layout(tmp_path)
    _enable_access(layout)
    monkeypatch.delenv("WOLTSPACE_ALLOWED_HOSTS", raising=False)
    fake_bin = _make_fake_tailscale(tmp_path, "echo 'not running' >&2; exit 1")
    monkeypatch.setenv("PATH", f"{fake_bin}:/usr/bin:/bin")
    check = doctor.remote_access_check(layout)
    assert check is not None
    assert check.status == "pass"


def test_doctor_warns_on_malformed_allowed_hosts(tmp_path, monkeypatch):
    layout = _layout(tmp_path)
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", "box.tail0000.ts.net, https://bad.host, *.wild.test")
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: None)
    checks = {c.name: c for c in doctor.run_doctor(layout, check_port=False)}
    assert "allowed-hosts" in checks
    assert checks["allowed-hosts"].status == "warn"
    assert "https://bad.host" in checks["allowed-hosts"].detail
    assert "*.wild.test" in checks["allowed-hosts"].detail


def test_doctor_and_server_allowed_host_patterns_agree():
    import server.app as app_mod

    samples = [
        ("box.tail0000.ts.net", True),
        ("lan-box:7777", True),
        ("my-mac.tail1234.ts.net.", True),
        ("https://bad.host", False),
        ("*.wild.test", False),
        ("user@box.tail0000.ts.net", False),
        ("bad_host.test", False),
    ]
    for token, expected_valid in samples:
        doctor_valid = doctor._allowed_hosts_check(token) is None
        server_valid = bool(app_mod._parse_extra_hosts(token))
        assert doctor_valid is expected_valid, f"doctor disagreed on {token!r}"
        assert server_valid is expected_valid, f"server disagreed on {token!r}"
