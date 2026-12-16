"""Shared settings files: one locked read-modify-write that never clobbers a bad file."""

import fcntl
import json
import os
import select
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "container" / "lib"
for extra in (ROOT, ROOT / "src", ROOT / "container", LIB):
    sys.path.insert(0, str(extra))

import apps  # noqa: E402
import harnesses  # noqa: E402
import server.app as app_module  # noqa: E402
import session_expiry  # noqa: E402
import settings_files  # noqa: E402
import transcription_settings  # noqa: E402
import wolts  # noqa: E402
from server import state  # noqa: E402
from settings_files import edit_json, settings_lock, write_text_atomic  # noqa: E402

TRAILING_COMMA = '{"inbox": {"native_hints": true},'
BAD_CONTENTS = [TRAILING_COMMA, "[]", '"str"', "123"]


@pytest.fixture
def lodge(tmp_path, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    monkeypatch.setenv("WOLTSPACE_DEFAULT_HARNESS", "codex")
    monkeypatch.setenv("BOT_ADAPTER", "telegram")
    monkeypatch.setattr(state, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(app_module, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(wolts, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(wolts, "CONFIG_FILE", tmp_path / "woltspace.json")
    return tmp_path


def _switch_wolt(root, monkeypatch):
    from bot import core

    (root / "alpha" / "wolt").mkdir(parents=True)
    monkeypatch.setattr(core, "WOLTS_DIR", root)
    for attr in ("WOLT_DIR", "MEMORY_DIR"):
        monkeypatch.setattr(core, attr, getattr(core, attr))
    for var in ("WOLTSPACE_WOLT_DIR", "WOLT_DIR", "WOLTSPACE_WOLT_NAME", "WOLT_NAME"):
        monkeypatch.setenv(var, "unset")
    assert core.switch_wolt("alpha") == "alpha"


def _starter_seed(root, monkeypatch):
    def installer(**_):
        raise AssertionError("the starter must not install over an unreadable config")

    record = state.install_starter_seed(installer=installer)
    assert record["result"]["state"] == "failed"


def _onboarding_route(root, monkeypatch):
    client = TestClient(app_module.app, base_url="http://localhost:7777")
    response = client.post("/onboarding/harness", json={"harness": "codex"})
    assert response.status_code == 400
    assert "nothing was saved" in response.json()["error"]


def _create_singleton(root, monkeypatch):
    with pytest.raises(ValueError):
        wolts.create_creature_wolt("beta", "wolf")
    assert not (root / "beta").exists()


# (name, the section key it writes or None, the call: raises -> error class, else aborts quietly)
WRITERS = [
    ("set_idle_timeout", "sessions", ValueError, lambda r, m: session_expiry.set_idle_timeout(3600)),
    ("set_active_creature", "creatures", ValueError, lambda r, m: wolts.set_active_creature("wolf", "alpha")),
    ("create_creature_wolt", "creatures", None, _create_singleton),
    ("select_onboarding_harness", "onboarding", ValueError, lambda r, m: state.select_onboarding_harness("codex")),
    ("apply_default_harness_from_env", "harness", None,
     lambda r, m: assert_false(state.apply_default_harness_from_env(installer=lambda **_: {}))),
    ("install_starter_seed", None, None, _starter_seed),
    ("POST /onboarding/harness", "harness", None, _onboarding_route),
    ("write_section", None, transcription_settings.SettingsInvalid,
     lambda r, m: transcription_settings.write_section(r / "woltspace.json", "speech", {"on": True})),
    ("set_default_harness", "harness", ValueError, lambda r, m: harnesses.set_default_harness("codex")),
    ("bot switch_wolt", "telegram", None, _switch_wolt),
]


def assert_false(value):
    assert value is False


def _cases():
    for name, key, error, call in WRITERS:
        for content in BAD_CONTENTS + (["oserror"] + ([json.dumps({key: "bad"})] if key else [])):
            yield pytest.param(content, error, call, id=f"{name}-{content[:12]}")


@pytest.mark.parametrize("content,error,call", list(_cases()))
def test_writer_refuses_an_unwritable_lodge_config_and_leaves_its_bytes(lodge, monkeypatch, content, error, call):
    path = lodge / "woltspace.json"
    path.write_text(TRAILING_COMMA if content == "oserror" else content)
    before = path.read_bytes()
    if content == "oserror":
        real = Path.read_text

        def read_text(self, *args, **kwargs):
            if self == path:
                raise PermissionError(13, "denied")
            return real(self, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", read_text)
    if error:
        with pytest.raises(error):
            call(lodge, monkeypatch)
    else:
        call(lodge, monkeypatch)
    assert path.read_bytes() == before


@pytest.mark.parametrize("content", BAD_CONTENTS)
def test_app_manifest_left_alone_when_unwritable(tmp_path, monkeypatch, content):
    manifest = tmp_path / "apps" / "pal" / "woltspace.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(content)
    monkeypatch.setattr(apps, "app_dir", lambda name: tmp_path / "apps" / name)
    apps._set_public("pal", True)
    assert manifest.read_text() == content
    apps._set_public("nunu", True)
    assert not (tmp_path / "apps" / "nunu").exists()


def test_missing_file_starts_empty_only_when_allowed(tmp_path):
    path = tmp_path / "nested" / "woltspace.json"
    with pytest.raises(FileNotFoundError):
        with edit_json(path, allow_missing=False) as data:
            data["x"] = 1
    assert not path.exists()
    with edit_json(path) as data:
        data["x"] = 1
    assert json.loads(path.read_text()) == {"x": 1}


def test_an_error_in_the_body_writes_nothing_and_releases_the_lock(tmp_path):
    path = tmp_path / "woltspace.json"
    path.write_text('{"keep": 1}')
    with pytest.raises(RuntimeError):
        with edit_json(path) as data:
            data["keep"] = 2
            raise RuntimeError("boom")
    assert path.read_text() == '{"keep": 1}'
    [lock] = (tmp_path / ".space" / "run" / "settings-locks").iterdir()
    fd = os.open(lock, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        os.close(fd)


@pytest.mark.parametrize("mode", [0o644, 0o600])
def test_atomic_write_keeps_mode_and_utf8_and_leaves_no_tmp(tmp_path, monkeypatch, mode):
    path = tmp_path / "config.json"
    path.write_text("{}")
    path.chmod(mode)
    write_text_atomic(path, "é\n")
    assert path.read_bytes() == "é\n".encode("utf-8")
    assert path.stat().st_mode & 0o7777 == mode

    def refuse(*_):
        raise OSError("disk full")

    monkeypatch.setattr(settings_files.os, "replace", refuse)
    with pytest.raises(OSError):
        write_text_atomic(path, "other")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["config.json"]


@pytest.mark.parametrize("outer_space", [False, True])
@pytest.mark.parametrize("relative", [
    "woltspace.json",
    "alpha/wolt/wolt.json",
    "apps/pal/woltspace.json",
    ".space/platform/config.json",
    "alpha/wolt/site/site.json",
])
def test_lock_lives_in_the_data_root_space_run(tmp_path, monkeypatch, relative, outer_space):
    if outer_space:
        (tmp_path / ".space").mkdir()
        root = tmp_path / "tests" / "lodge"
    else:
        root = tmp_path / "lodge"
    tmp = tmp_path / "tmpdir"
    tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp))
    path = root / relative
    path.parent.mkdir(parents=True)
    if path.name == "site.json":
        (root / ".space").mkdir()  # any other file is found through its lodge's .space
    with settings_lock(path):
        pass
    locks = root / ".space" / "run" / "settings-locks"
    [lock] = locks.iterdir()
    assert lock.suffix == ".lock"
    assert locks.stat().st_mode & 0o777 == 0o700
    assert lock.stat().st_mode & 0o777 == 0o600
    assert [p for p in tmp_path.rglob("*.lock") if p != lock] == []
    assert list(tmp.iterdir()) == []


HOLDER = """
import sys
sys.path.insert(0, sys.argv[1])
from settings_files import edit_json
with edit_json(sys.argv[2]) as data:
    data[sys.argv[3]] = 1
    print("held", flush=True)
    sys.stdin.readline()
"""


def test_writers_with_different_tmpdirs_take_turns(tmp_path):
    path = tmp_path / "woltspace.json"
    path.write_text("{}")

    def start(key):
        tmp = tmp_path / f"tmp-{key}"
        tmp.mkdir()
        env = {**os.environ, "TMPDIR": str(tmp)}
        return subprocess.Popen(
            [sys.executable, "-c", HOLDER, str(LIB), str(path), key],
            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        )

    first = start("alpha")
    second = None
    try:
        assert first.stdout.readline() == "held\n"
        second = start("beta")
        assert select.select([second.stdout], [], [], 1)[0] == []  # still waiting for the lock
        first.communicate("\n", timeout=10)
        assert second.stdout.readline() == "held\n"
        second.communicate("\n", timeout=10)
    finally:
        for proc in (first, second):
            if proc and proc.poll() is None:
                proc.kill()
    assert json.loads(path.read_text()) == {"alpha": 1, "beta": 1}


def test_starter_seed_recorded_once_is_not_rewritten(lodge):
    path = lodge / "woltspace.json"
    path.write_text(json.dumps({"starter_seed": {"result": {"state": "installed"}}}))
    before = path.stat()
    assert state.install_starter_seed()["result"] == {"state": "installed"}
    after = path.stat()
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)


def test_wolts_dir_patched_alone_keeps_config_and_lock_under_it(tmp_path, monkeypatch):
    root = tmp_path / "lodge"
    root.mkdir()
    stale = tmp_path / "stale"
    stale.write_text("")  # a file: any lock dir or config under it fails
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(root))
    monkeypatch.setattr(wolts, "WOLTS_DIR", root)
    monkeypatch.setattr(wolts, "_DEFAULT_CONFIG_FILE", stale / "woltspace.json")
    monkeypatch.setattr(wolts, "CONFIG_FILE", stale / "woltspace.json")

    assert wolts.create_creature_wolt("luna", "wolf")["demoted"] is None
    assert wolts.create_creature_wolt("fang", "wolf")["demoted"] == "luna"
    wolts.set_active_creature("dog", "pal")

    config = json.loads((root / "woltspace.json").read_text())
    assert config["creatures"] == {"active_wolf": "fang", "active_dog": "pal"}
    assert (root / ".space" / "run" / "settings-locks").is_dir()
    assert stale.read_text() == ""

    monkeypatch.setattr(wolts, "CONFIG_FILE", tmp_path / "patched.json")  # an explicit patch still wins
    wolts.set_active_creature("dog", "nunu")
    assert json.loads((tmp_path / "patched.json").read_text())["creatures"] == {"active_dog": "nunu"}
