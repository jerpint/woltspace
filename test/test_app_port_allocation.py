"""Real process and SQLite tests for lodge-local HTTP port assignments."""
import json
import socket
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "container/lib"))
import apps


@pytest.fixture
def lodge(tmp_path, monkeypatch):
    monkeypatch.setattr(apps, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(apps, "APPS_DIR", tmp_path / "apps")
    monkeypatch.setattr(apps, "LEGACY_PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(apps, "_RUNNING_STATE_DIR", tmp_path / "state")
    yield tmp_path
    for state in apps._all_states():
        apps.stop_app(state["name"])


def install(name, **fields):
    folder = apps.APPS_DIR / name
    folder.mkdir(parents=True)
    manifest = dict(name=name, keeper="me", start=f'{sys.executable} -m http.server "$PORT"')
    manifest.update(fields)
    (folder / apps.MANIFEST).write_text(json.dumps(manifest))


def test_concurrent_launch_and_restart(lodge):
    apps.apps_restore()
    install("a", port=4400)
    install("b", port=4400)
    with ThreadPoolExecutor(3) as workers:
        a, b, again = workers.map(apps.start_app, ["a", "b", "a"])
    assert a["pid"] == again["pid"]
    assert a["port"] != b["port"]
    assert 4400 in (a["port"], b["port"])
    assert {r["name"] for r in apps.running_apps()} == {"a", "b"}
    assert apps.restart_app("a")["port"] == a["port"]


def test_legacy_conflicts_and_manual_repair(lodge):
    install("first", port=4500)
    install("second", port=4500)
    install("other")
    apps.apps_restore()
    assert apps.port_status() == ({}, {"first": 4500, "second": 4500})
    with pytest.raises(RuntimeError, match="historical"):
        apps.start_app("first")
    assert apps.start_app("other")["port"] != 4500
    assert apps.reassign_app_port("second", 4501) == 4501
    assert apps.reassign_app_port("first", 4500) == 4500
    assert apps.start_app("first")["port"] == 4500
    with pytest.raises(RuntimeError, match="Stop"):
        apps.reassign_app_port("first", 4502)


def test_foreign_listener_between_probe_and_launch(lodge, monkeypatch):
    apps.apps_restore()
    install("late", port=4510)
    popen = apps.subprocess.Popen
    with socket.socket() as foreign:
        def race(*args, **kwargs):
            foreign.bind(("127.0.0.1", int(kwargs["env"]["PORT"])))
            foreign.listen()
            return popen(*args, **kwargs)
        monkeypatch.setattr(apps.subprocess, "Popen", race)
        with pytest.raises(RuntimeError, match="before binding"):
            apps.start_app("late")
        assert apps.running_apps() == []
        assert apps._read_state("late") is None
        assert apps.port_status()[0]["late"] == 4510


def test_external_occupancy_falls_back_only_on_first_assignment(lodge):
    apps.apps_restore()
    with socket.socket() as foreign:
        foreign.bind(("127.0.0.1", 4511))
        foreign.listen()
        install("fresh", port=4511)
        assert apps.start_app("fresh")["port"] != 4511
        install("stopped")
        with pytest.raises(RuntimeError, match="unavailable"):
            apps.reassign_app_port("stopped", 4511)


def test_occupied_restored_assignment_is_retained(lodge):
    apps.apps_restore()
    install("restored", port=4520)
    assert apps.reassign_app_port("restored", 4521) == 4521
    with socket.socket() as foreign:
        foreign.bind(("127.0.0.1", 4521))
        foreign.listen()
        with pytest.raises(RuntimeError, match="4521.*occupied"):
            apps.start_app("restored")
    assert apps.start_app("restored")["port"] == 4521


@pytest.mark.parametrize("value", [True, "4100", 0, 65536])
def test_invalid_preference(value):
    with pytest.raises(ValueError):
        apps.WoltspaceApp(name="app", keeper="me", port=value)
