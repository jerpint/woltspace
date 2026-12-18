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


def test_host_cli_and_container_lock_filename_parity(tmp_path, monkeypatch):
    from woltspace import container_entrypoint

    host_root = tmp_path / "home" / "user" / "lodge" / "wolts"
    container_root = tmp_path / "workspace" / "wolts"
    host_root.mkdir(parents=True)
    container_root.mkdir(parents=True)
    monkeypatch.setattr(container_entrypoint, "HOME", tmp_path / "fake-home")

    # Real host CLI writer on host_root/woltspace.json
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(host_root))
    harnesses.set_default_harness("codex")
    # Real container writer on container_root/woltspace.json
    container_entrypoint.scaffold_wolt("alpha", container_root, ROOT)

    [host_lock] = (host_root / ".space" / "run" / "settings-locks").iterdir()
    [container_lock] = (container_root / ".space" / "run" / "settings-locks").iterdir()
    assert settings_files._data_root((host_root / "woltspace.json").resolve()) == host_root.resolve()
    assert settings_files._data_root((container_root / "woltspace.json").resolve()) == container_root.resolve()
    assert host_lock.name == container_lock.name

    for relative in (
        "woltspace.json",
        "alpha/wolt/wolt.json",
        "apps/pal/woltspace.json",
        ".space/platform/config.json",
    ):
        host_path = host_root / relative
        container_path = container_root / relative
        host_path.parent.mkdir(parents=True, exist_ok=True)
        container_path.parent.mkdir(parents=True, exist_ok=True)
        assert settings_files._data_root(host_path.resolve()) == host_root.resolve()
        assert settings_files._data_root(container_path.resolve()) == container_root.resolve()
        assert settings_files._lock_path(host_path).name == settings_files._lock_path(container_path).name


def test_lock_falls_back_to_per_uid_tempdir_when_no_data_root(tmp_path, monkeypatch):
    tmp = tmp_path / "tmpdir"
    tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp))
    standalone = tmp_path / "standalone" / "custom.json"
    standalone.parent.mkdir(parents=True)

    assert settings_files._data_root(standalone.resolve()) is None
    with settings_lock(standalone):
        pass

    assert list(tmp_path.rglob(".space")) == []
    lock_dir = tmp / f"woltspace-settings-locks-{os.getuid()}"
    [lock] = lock_dir.iterdir()
    assert lock.suffix == ".lock"
    assert lock_dir.stat().st_mode & 0o777 == 0o700
    assert lock.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    "content",
    BAD_CONTENTS + ['{"telegram": "bad"}', '{"claude": "bad"}', "oserror"],
)
def test_scaffold_wolt_refuses_corrupt_woltspace_json_without_crashing(tmp_path, monkeypatch, capsys, content):
    from woltspace import container_entrypoint

    monkeypatch.setattr(container_entrypoint, "HOME", tmp_path / "fake-home")
    wolts_dir = tmp_path / "wolts"
    wolts_dir.mkdir()
    config_file = wolts_dir / "woltspace.json"
    config_file.write_text(TRAILING_COMMA if content == "oserror" else content)
    before = config_file.read_bytes()

    if content == "oserror":
        real = Path.read_text

        def read_text(self, *args, **kwargs):
            if self == config_file:
                raise PermissionError(13, "denied")
            return real(self, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", read_text)

    wolt_dir = container_entrypoint.scaffold_wolt("alpha", wolts_dir, ROOT)
    assert (wolt_dir / "wolt" / "wolt.json").is_file()
    assert config_file.read_bytes() == before
    assert "[entrypoint] warning:" in capsys.readouterr().err


def test_scaffold_wolt_and_lodge_preserve_existing_settings(tmp_path, monkeypatch):
    from woltspace import container_entrypoint

    fake_home = tmp_path / "fake-home"
    fake_home.mkdir()
    monkeypatch.setattr(container_entrypoint, "HOME", fake_home)
    wolts_dir = tmp_path / "wolts"
    wolts_dir.mkdir()
    config_file = wolts_dir / "woltspace.json"

    # Missing woltspace.json on fresh dir: scaffold_lodge creates it with NEW_LODGE_DEFAULTS atomically under the lock
    container_entrypoint.scaffold_lodge(wolts_dir, ROOT)
    assert json.loads(config_file.read_text()) == {
        **container_entrypoint.NEW_LODGE_DEFAULTS,
        "telegram": {"model": "claude-haiku-4-5", "active_wolt": ""},
        "claude": {"default_wolt": ""},
    }
    assert (wolts_dir / ".space" / "run" / "settings-locks").is_dir()

    # Valid woltspace.json: scaffold_wolt preserves existing keys
    config_file.write_text(json.dumps({"inbox": {"native_hints": True}}, indent=2) + "\n")
    container_entrypoint.scaffold_wolt("alpha", wolts_dir, ROOT)
    data = json.loads(config_file.read_text())
    assert data["inbox"] == {"native_hints": True}
    assert data["telegram"]["active_wolt"] == "alpha"
    assert data["claude"]["default_wolt"] == "alpha"

    # Existing (including corrupt) woltspace.json: scaffold_lodge leaves bytes untouched
    config_file.write_text(TRAILING_COMMA)
    before = config_file.read_bytes()
    container_entrypoint.scaffold_lodge(wolts_dir, ROOT)
    assert config_file.read_bytes() == before


@pytest.mark.parametrize("content", BAD_CONTENTS + ["oserror"])
def test_set_app_keeper_and_put_route_refuse_corrupt_manifest(lodge, monkeypatch, content):
    (lodge / "alpha" / "wolt").mkdir(parents=True)
    (lodge / "alpha" / "wolt" / "wolt.json").write_text(json.dumps({"name": "alpha", "type": "beaver"}))
    manifest = lodge / "apps" / "pal" / "woltspace.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(TRAILING_COMMA if content == "oserror" else content)
    before = manifest.read_bytes()
    monkeypatch.setattr(apps, "app_dir", lambda name: lodge / "apps" / name)
    monkeypatch.setattr(apps, "WOLTS_DIR", lodge)
    monkeypatch.setattr(apps, "APPS_DIR", lodge / "apps")

    if content == "oserror":
        real = Path.read_text

        def read_text(self, *args, **kwargs):
            if self == manifest:
                raise PermissionError(13, "denied")
            return real(self, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", read_text)

    with pytest.raises(settings_files.SettingsCorruptError):
        apps.set_app_keeper("pal", "alpha")
    assert manifest.read_bytes() == before

    client = TestClient(app_module.app, base_url="http://localhost:7777")
    resp = client.put("/apps/pal", json={"keeper": "alpha"})
    assert resp.status_code == 400
    assert manifest.read_bytes() == before

    with pytest.raises(ValueError, match="App missing not found"):
        apps.set_app_keeper("missing", "alpha")
    resp_missing = client.put("/apps/missing", json={"keeper": "alpha"})
    assert resp_missing.status_code == 404


def test_set_app_keeper_and_set_public_serialize_on_same_lock(lodge, monkeypatch):
    import threading

    manifest = lodge / "apps" / "pal" / "woltspace.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({
        "name": "pal",
        "stack": "python",
        "port": 4001,
        "start": "python3 app.py",
        "keeper": "alpha",
        "public": False,
    }))
    monkeypatch.setattr(apps, "app_dir", lambda name: lodge / "apps" / name)
    monkeypatch.setattr(apps, "_read_state", lambda name: None)

    inside = threading.Event()
    release = threading.Event()
    real_write = settings_files.write_json_atomic
    first_call = [True]

    def paused_write(path, data, **dumps):
        if first_call[0]:
            first_call[0] = False
            inside.set()
            assert release.wait(5)
        return real_write(path, data, **dumps)

    monkeypatch.setattr(settings_files, "write_json_atomic", paused_write)

    errors = []

    def run_keeper():
        try:
            apps.set_app_keeper("pal", "beta")
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def run_public():
        try:
            apps._set_public("pal", True)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    t1 = threading.Thread(target=run_keeper)
    t1.start()
    assert inside.wait(5)
    t2 = threading.Thread(target=run_public)
    t2.start()
    t2.join(0.2)
    assert t2.is_alive()  # blocked on the same settings lock
    release.set()
    t1.join(5)
    t2.join(5)

    assert not errors
    saved = json.loads(manifest.read_text())
    assert saved["keeper"] == "beta"
    assert saved["public"] is True
    assert list((lodge / ".space" / "run" / "settings-locks").glob("*.lock"))


@pytest.mark.parametrize("content", BAD_CONTENTS)
def test_wolt_settings_and_creature_routes_refuse_corrupt_wolt_json(lodge, content):
    wolt_json = lodge / "alpha" / "wolt" / "wolt.json"
    wolt_json.parent.mkdir(parents=True)
    wolt_json.write_text(content)
    before = wolt_json.read_bytes()

    client = TestClient(app_module.app, base_url="http://localhost:7777")
    r_patch = client.patch("/wolts/alpha/settings", json={"display_name": "Alpha"})
    assert r_patch.status_code == 400
    assert wolt_json.read_bytes() == before

    r_creature = client.post("/wolts/alpha/creature", json={"type": "beaver"})
    assert r_creature.status_code == 400
    assert wolt_json.read_bytes() == before

    r_missing_patch = client.patch("/wolts/missing/settings", json={"display_name": "Missing"})
    assert r_missing_patch.status_code == 404
    assert "wolt not found" in r_missing_patch.json()["error"]

    r_missing_creature = client.post("/wolts/missing/creature", json={"type": "beaver"})
    assert r_missing_creature.status_code == 404
    assert "wolt not found" in r_missing_creature.json()["error"]


@pytest.mark.parametrize("content", BAD_CONTENTS)
def test_follow_site_emoji_refuses_corrupt_site_json(lodge, content):
    site_json = lodge / "alpha" / "wolt" / "site" / "site.json"
    site_json.parent.mkdir(parents=True)
    site_json.write_text(content)
    before = site_json.read_bytes()

    assert app_module._follow_site_emoji("alpha", "raccoon", "beaver") is False
    assert site_json.read_bytes() == before


# --- New-lodge-only defaults: woltspace.json + .env (PR #800 V3) -------------

def test_scaffold_lodge_seeds_new_lodge_defaults_and_env_on_fresh_dir(tmp_path, monkeypatch):
    from woltspace import container_entrypoint

    monkeypatch.setattr(container_entrypoint, "HOME", tmp_path / "fake-home")
    (tmp_path / "fake-home").mkdir()

    # Empty dir: seeds both woltspace.json (5 defaults + container base) and .env (0600)
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    container_entrypoint.scaffold_lodge(fresh, ROOT)
    cfg = json.loads((fresh / "woltspace.json").read_text())
    assert cfg == {
        **container_entrypoint.NEW_LODGE_DEFAULTS,
        "telegram": {"model": "claude-haiku-4-5", "active_wolt": ""},
        "claude": {"default_wolt": ""},
    }
    assert "conversation_log" not in cfg and "page_lodge_chat" not in cfg
    env_file = fresh / ".env"
    assert env_file.is_file()
    assert env_file.stat().st_mode & 0o777 == 0o600
    assert "WOLTSPACE_SHARING_ENABLED=false\n" in env_file.read_text()
    assert "WOLTSPACE_PUBLIC_TUNNEL=false\n" in env_file.read_text()

    # Pre-existing .env (e.g. after woltspace init): seeds woltspace.json, leaves .env bytes untouched
    env_only = tmp_path / "env-only"
    env_only.mkdir()
    original_env = b"WOLTSPACE_PUBLIC_TUNNEL=false\nCUSTOM=1\n"
    (env_only / ".env").write_bytes(original_env)
    container_entrypoint.scaffold_lodge(env_only, ROOT)
    assert json.loads((env_only / "woltspace.json").read_text()) == {
        **container_entrypoint.NEW_LODGE_DEFAULTS,
        "telegram": {"model": "claude-haiku-4-5", "active_wolt": ""},
        "claude": {"default_wolt": ""},
    }
    assert (env_only / ".env").read_bytes() == original_env


@pytest.mark.parametrize("marker", [
    "lodge_db", "platform", "registry", "wolt", "app", "legacy_project",
    "existing_json", "corrupt_json", "symlink_json",
])
def test_scaffold_lodge_never_flips_defaults_or_touches_env_on_existing_lodge(tmp_path, monkeypatch, marker):
    from woltspace import container_entrypoint

    monkeypatch.setattr(container_entrypoint, "HOME", tmp_path / "fake-home")
    (tmp_path / "fake-home").mkdir()
    wolts_dir = tmp_path / marker
    wolts_dir.mkdir()

    if marker == "lodge_db":
        (wolts_dir / ".space").mkdir(parents=True)
        (wolts_dir / ".space" / "lodge.db").write_bytes(b"")
    elif marker == "platform":
        (wolts_dir / ".space" / "platform").mkdir(parents=True)
    elif marker == "registry":
        (wolts_dir / ".state" / "registry").mkdir(parents=True)
    elif marker == "wolt":
        (wolts_dir / "alpha" / "wolt").mkdir(parents=True)
        (wolts_dir / "alpha" / "wolt" / "wolt.json").write_text("{}")
    elif marker == "app":
        (wolts_dir / "apps" / "demo").mkdir(parents=True)
    elif marker == "legacy_project":
        (wolts_dir / "projects" / "demo").mkdir(parents=True)
    elif marker == "existing_json":
        (wolts_dir / "woltspace.json").write_text('{"custom": 1}')
    elif marker == "corrupt_json":
        (wolts_dir / "woltspace.json").write_text("{not json")
    elif marker == "symlink_json":
        target = tmp_path / "target.json"
        target.write_text('{"custom": 2}')
        (wolts_dir / "woltspace.json").symlink_to(target)

    container_entrypoint.scaffold_lodge(wolts_dir, ROOT)
    assert not (wolts_dir / ".env").exists()

    if marker == "existing_json":
        assert json.loads((wolts_dir / "woltspace.json").read_text()) == {"custom": 1}
    elif marker == "corrupt_json":
        assert (wolts_dir / "woltspace.json").read_text() == "{not json"
    elif marker == "symlink_json":
        assert (wolts_dir / "woltspace.json").is_symlink()
    else:
        cfg = json.loads((wolts_dir / "woltspace.json").read_text())
        assert cfg == {
            "telegram": {"model": "claude-haiku-4-5", "active_wolt": ""},
            "claude": {"default_wolt": ""},
        }
        assert "inbox" not in cfg and "teams" not in cfg and "sessions" not in cfg


def test_new_lodge_defaults_reader_and_flag_registry_parity(tmp_path, monkeypatch):
    from dotenv import dotenv_values

    import conversation_log
    import flag_parse
    import flag_registry as fr
    import harnesses
    import inbox
    import session_expiry
    import site_shell
    import team_roster
    from woltspace import tunnel_flag
    from woltspace.container_entrypoint import seed_new_lodge_config

    fresh = tmp_path / "fresh"
    fresh.mkdir()
    assert seed_new_lodge_config(fresh, ROOT) is True
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(fresh))
    assert inbox.enabled(fresh) is True
    assert inbox.native_hints(fresh) is True
    assert team_roster.discovery_enabled(fresh) is True
    assert harnesses.configured_default_level() == "auto"
    assert session_expiry.get_idle_timeout() == 28800
    assert conversation_log.enabled(fresh) is False
    assert site_shell.lodge_chat_configured(fresh) is False
    env_vals = dotenv_values(fresh / ".env")
    assert flag_parse.enabled(env_vals.get("WOLTSPACE_SHARING_ENABLED"), True) is False
    assert tunnel_flag.resolve({}, fresh / ".env", default=True) == (False, True)  # beats the container default

    report = fr.build_report(
        fr.load_config(fresh),
        {key: env_vals[key] for key in ("WOLTSPACE_SHARING_ENABLED", "WOLTSPACE_PUBLIC_TUNNEL")},
        environment="server environment",
        observed=fr.LIVE,
    )
    rows = {r["flag"]: r for r in report["rows"]}
    assert rows["inbox.enabled"]["state"] == "on"
    assert rows["inbox.native_hints"]["state"] == "on"
    assert rows["teams.discovery"]["state"] == "on"
    assert rows["sessions.default_execution_policy"]["state"] == "on"
    assert rows["sessions.default_execution_policy"]["note"] == "set to auto"
    assert rows["sessions.idle_timeout_seconds"]["state"] == "on"
    assert rows["WOLTSPACE_SHARING_ENABLED"]["state"] == "off"
    assert rows["WOLTSPACE_PUBLIC_TUNNEL"]["state"] == "off"
    assert rows["conversation_log.enabled"]["state"] == "off"
    assert rows["page_lodge_chat.enabled"]["state"] == "off"

    # Existing unconfigured lodge keeps all historical defaults
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(legacy))
    assert inbox.enabled(legacy) is False
    assert inbox.native_hints(legacy) is False
    assert team_roster.discovery_enabled(legacy) is False
    assert harnesses.configured_default_level() is None
    assert session_expiry.get_idle_timeout() == 86400
    assert flag_parse.enabled(None, True) is True
    assert tunnel_flag.resolve({}, legacy / ".env", default=True) == (True, True)  # 0.6 container default kept
    assert conversation_log.enabled(legacy) is False
    assert site_shell.lodge_chat_configured(legacy) is False


def test_lifecycle_start_seeds_fresh_native_lodge_and_surfaces_seed_error(tmp_path, monkeypatch, capsys):
    from woltspace import cli, lifecycle
    from woltspace.container_entrypoint import NEW_LODGE_DEFAULTS
    from woltspace.layout import RuntimeLayout

    class _FakeProc:
        pid = 424242

        def poll(self):
            return None

    monkeypatch.setattr(lifecycle, "inspect_instance", lambda layout: {"state": "stopped"})
    monkeypatch.setattr(lifecycle, "run_doctor", lambda *a, **k: [])
    monkeypatch.setattr(lifecycle, "doctor_ok", lambda checks: True)
    monkeypatch.setattr(lifecycle, "sync_claude_md_platform_section", lambda *a, **k: None)
    monkeypatch.setattr(lifecycle, "sync_platform_skills", lambda *a, **k: None)
    monkeypatch.setattr(lifecycle, "normalize_platform_hooks", lambda *a, **k: None)

    def _run(wolts_dir: Path):
        layout = RuntimeLayout(
            wolts_dir=wolts_dir, install_root=ROOT, host="127.0.0.1", port=18777, isolation="host",
        )
        seen_id = {}

        def fake_popen(cmd, **kwargs):
            seen_id["id"] = cmd[cmd.index("--instance-id") + 1]
            return _FakeProc()

        monkeypatch.setattr(lifecycle.subprocess, "Popen", fake_popen)
        monkeypatch.setattr(lifecycle, "read_health", lambda ep: {"ok": True, "instance_id": seen_id["id"]})
        code, payload = lifecycle.start(layout, timeout=1.0)
        assert code == 0 and payload["state"] == "healthy"
        return payload

    # Brand-new native wolts_dir -> seeds woltspace.json + .env (0600)
    fresh = tmp_path / "fresh-native"
    _run(fresh)
    assert json.loads((fresh / "woltspace.json").read_text()) == NEW_LODGE_DEFAULTS
    assert (fresh / ".env").is_file()
    assert (fresh / ".env").stat().st_mode & 0o777 == 0o600
    assert "WOLTSPACE_SHARING_ENABLED=false\n" in (fresh / ".env").read_text()
    assert "WOLTSPACE_PUBLIC_TUNNEL=false\n" in (fresh / ".env").read_text()

    # Existing native wolts_dir (.space/platform present) -> leaves woltspace.json and .env absent
    existing = tmp_path / "existing-native"
    (existing / ".space" / "platform").mkdir(parents=True)
    _run(existing)
    assert not (existing / "woltspace.json").exists()
    assert not (existing / ".env").exists()

    # Error surfacing: lifecycle.start() records lodge_config_seed_error and cli._start prints it
    from woltspace import container_entrypoint
    broken = tmp_path / "broken-native"
    monkeypatch.setattr(container_entrypoint, "seed_new_lodge_config", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    payload = _run(broken)
    assert payload["lodge_config_seed_error"] == "OSError: disk full"

    monkeypatch.setattr(lifecycle, "start", lambda *a, **k: (0, {**payload, "tunnel": {"mode": "off"}}))
    monkeypatch.setattr(cli.RuntimeLayout, "from_env", classmethod(lambda cls, **kw: RuntimeLayout(
        wolts_dir=broken, install_root=ROOT, host="127.0.0.1", port=18777, isolation="host",
    )))
    args = type("Args", (), {"wolts_dir": None, "host": None, "port": None, "timeout": 1.0, "json": False})()
    assert cli._start(args) == 0
    assert "defaults: not seeded (OSError: disk full)" in capsys.readouterr().out
