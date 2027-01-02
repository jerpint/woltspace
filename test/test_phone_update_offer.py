"""The Lodge page's update offer: what the daily check turns into, and what the owner's tap may start."""

from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONNECTOR_PATH = ROOT / "container" / "connectors" / "phone" / "phone_connector.py"


@pytest.fixture
def mod(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("phone_connector_update_offer_mod", CONNECTOR_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "DATA", tmp_path)
    return module


def _answers(monkeypatch, mod, payload, code=0):
    seen = []

    def run(argv, **kwargs):
        seen.append(argv)
        out = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.CompletedProcess(argv, code, out, "")

    monkeypatch.setattr(mod.subprocess, "run", run)
    return seen


def test_a_release_on_the_installed_line_is_offered_for_a_direct_install(mod, monkeypatch):
    seen = _answers(monkeypatch, mod, {"ok": True, "installed": "0.6.8", "target": "0.6.9", "update_available": True,
                                      "release_notes": "https://elsewhere.example/x", "newer_line": "0.7.0"})
    assert mod.check_update() == {
        "installed": "0.6.8", "target": "0.6.9", "direct": True,
        "notes": "https://github.com/jerpint/woltspace/releases/tag/v0.6.9",  # built here, never taken from the answer
    }
    assert seen[0][1:] == ["-m", "woltspace", "update", "--check", "--json"]


def test_a_newer_line_alone_is_shown_but_never_installed_from_the_page(mod, monkeypatch):
    _answers(monkeypatch, mod, {"ok": True, "installed": "0.6.8", "target": "0.6.8", "update_available": False,
                                "newer_line": "0.7.0"})
    info = mod.check_update()
    assert info == {"installed": "0.6.8", "target": "0.7.0", "direct": False,
                    "notes": "https://github.com/jerpint/woltspace/releases/tag/v0.7.0"}
    mod._update["info"] = info
    assert mod.start_update("0.7.0")[0] == 409


@pytest.mark.parametrize("payload", [
    {"ok": True, "installed": "0.6.8", "target": "0.6.8", "update_available": False, "newer_line": None},
    {"ok": False, "error": "container/external lodges must be updated by host tooling"},
    {"ok": True, "installed": "0.6.8", "target": "0.6.9; rm -rf", "update_available": True},
    "not json",
    [],
])
def test_nothing_newer_a_host_updated_lodge_and_a_bad_answer_offer_nothing(mod, monkeypatch, payload):
    _answers(monkeypatch, mod, payload)
    assert mod.check_update() is None


def test_a_check_that_cannot_run_offers_nothing(mod, monkeypatch):
    def run(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 60)

    monkeypatch.setattr(mod.subprocess, "run", run)
    assert mod.check_update() is None


class _Run:
    def __init__(self, code=None):
        self.code = code

    def poll(self):
        return self.code


def test_the_tap_installs_only_the_release_on_offer_and_only_once(mod, monkeypatch):
    started = []

    def popen(argv, **kwargs):
        started.append((argv, kwargs))
        return _Run()

    monkeypatch.setattr(mod.subprocess, "Popen", popen)
    assert mod.start_update("0.6.9")[0] == 409  # nothing on offer yet
    mod._update["info"] = {"installed": "0.6.8", "target": "0.6.9", "notes": "n", "direct": True}
    assert mod.start_update("0.6.10")[0] == 409  # another release than the one shown
    assert mod.start_update(None)[0] == 409
    assert started == []
    assert mod.start_update("0.6.9") == (202, {"ok": True, "target": "0.6.9", "attempt": 1, "since": mod.UPDATE_SINCE})
    argv, kwargs = started[0]
    assert argv[1:] == ["-m", "woltspace", "update", "--version", "0.6.9", "--yes", "--json"]
    assert kwargs["start_new_session"] is True  # it outlives the lodge's stop, which takes this program down
    assert mod.update_offer()["running"] is True
    assert mod.update_offer()["attempt"] == 1
    assert mod.start_update("0.6.9")[0] == 409  # already running
    assert len(started) == 1


def test_the_install_is_told_which_lodge_it_is_about(mod, monkeypatch, tmp_path):
    # a connector's environment does not name the lodge's data folder: the command would look at the default one
    monkeypatch.delenv("WOLTSPACE_WOLTS_DIR", raising=False)
    monkeypatch.delenv("WOLTS_DIR", raising=False)
    data = tmp_path / "elsewhere" / "wolts" / ".space" / "phone"
    data.mkdir(parents=True)
    monkeypatch.setattr(mod, "DATA", data)
    started = []
    monkeypatch.setattr(mod.subprocess, "Popen", lambda argv, **kwargs: started.append(kwargs) or _Run())
    seen = []

    def run(argv, **kwargs):
        seen.append(kwargs)
        return subprocess.CompletedProcess(argv, 0, "{}", "")

    monkeypatch.setattr(mod.subprocess, "run", run)
    mod.check_update()
    mod._update["info"] = {"installed": "0.6.8", "target": "0.6.9", "notes": "n", "direct": True}
    assert mod.start_update("0.6.9")[0] == 202
    lodge = str((tmp_path / "elsewhere" / "wolts").resolve())
    assert seen[0]["env"]["WOLTSPACE_WOLTS_DIR"] == lodge
    assert started[0]["env"]["WOLTSPACE_WOLTS_DIR"] == lodge
    assert started[0]["env"]["PATH"]  # the rest of the environment is kept

    # the command starts the lodge again: what is this program's own does not go with it
    monkeypatch.setenv("WOLTSPACE_CONNECTOR_TOKEN", "secret")
    monkeypatch.setenv("WOLTSPACE_CONNECTOR_DATA", str(data))
    monkeypatch.setenv("WOLTSPACE_CONNECTOR_SOCKET", "/run/phone.sock")
    monkeypatch.setenv("PYTHONPATH", "/bundle/container/lib")
    mod._update["run"] = None
    mod.check_update()
    assert mod.start_update("0.6.9")[0] == 202
    for given in (seen[-1]["env"], started[-1]["env"]):
        assert "PYTHONPATH" not in given
        assert not [key for key in given if key.startswith("WOLTSPACE_CONNECTOR_")]
        assert given["WOLTSPACE_WOLTS_DIR"] == lodge and given["PATH"]

    # named already, or a folder that is not a lodge's: nothing is guessed
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", "/said/already")
    assert mod._woltspace_environment()["WOLTSPACE_WOLTS_DIR"] == "/said/already"
    monkeypatch.delenv("WOLTSPACE_WOLTS_DIR")
    monkeypatch.setattr(mod, "DATA", tmp_path)
    assert "WOLTSPACE_WOLTS_DIR" not in mod._woltspace_environment()


def test_a_failed_install_says_why_and_can_be_tried_again(mod, monkeypatch, tmp_path):
    monkeypatch.setattr(mod.subprocess, "Popen", lambda argv, **kwargs: _Run())
    mod._update["info"] = {"installed": "0.6.8", "target": "0.6.9", "notes": "n", "direct": True}
    mod._update["run"] = _Run(1)
    (tmp_path / "update.log").write_text(json.dumps({"ok": False, "error": "lodge state is 'degraded'; resolve it before updating"}))
    offer = mod.update_offer()
    assert "running" not in offer
    assert offer["error"] == "lodge state is 'degraded'; resolve it before updating"
    (tmp_path / "update.log").write_text("")
    assert mod.update_offer()["error"] == "the update did not finish"
    assert mod.start_update("0.6.9")[0] == 202


def test_a_running_install_stays_shown_as_its_own_release_whatever_a_later_check_says(mod, monkeypatch):
    run = _Run()
    monkeypatch.setattr(mod.subprocess, "Popen", lambda argv, **kwargs: run)
    a = {"installed": "0.6.8", "target": "0.6.9", "notes": "a", "direct": True}
    b = {"installed": "0.6.8", "target": "0.6.10", "notes": "b", "direct": True}
    mod._update["info"] = dict(a)
    assert mod.start_update("0.6.9")[0] == 202
    mod._update["info"] = None  # the daily check came back with nothing
    assert mod.update_offer() == {**a, "running": True, "attempt": 1, "since": mod.UPDATE_SINCE}
    mod._update["info"] = dict(b)  # or with another release
    assert mod.update_offer() == {**a, "running": True, "attempt": 1, "since": mod.UPDATE_SINCE}
    assert mod.start_update("0.6.10")[0] == 409  # one install at a time


def test_a_failure_is_not_said_about_another_release(mod, monkeypatch, tmp_path):
    run = _Run()
    monkeypatch.setattr(mod.subprocess, "Popen", lambda argv, **kwargs: run)
    mod._update["info"] = {"installed": "0.6.8", "target": "0.6.9", "notes": "a", "direct": True}
    assert mod.start_update("0.6.9")[0] == 202
    run.code = 1
    (tmp_path / "update.log").write_text(json.dumps({"ok": False, "error": "no network"}))
    assert mod.update_offer()["error"] == "no network"
    mod._update["info"] = {"installed": "0.6.8", "target": "0.6.10", "notes": "b", "direct": True}
    offer = mod.update_offer()
    assert offer["target"] == "0.6.10" and "error" not in offer and "running" not in offer
    mod._update["info"] = None
    assert mod.update_offer() is None


def test_no_offer_means_no_field_for_the_page(mod):
    mod._update["info"] = None
    assert mod.update_offer() is None
