"""Tests for native Antigravity inbox delivery (antigravity-agentapi) and wake resume."""

from __future__ import annotations

import json
import os
import shlex
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

LIB_DIR = Path(__file__).resolve().parent.parent / "container" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import harnesses
import inbox_wake
import native_adapters
import sessions
from woltspace import backup

UUID_A = "11111111-2222-3333-4444-555555555555"
UUID_B = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def test_prepare_antigravity_creates_dir_and_prunes_legacy_hooks(tmp_path):
    workdir = tmp_path / "wolt-a"
    hooks_dir = workdir / ".agents"
    hooks_dir.mkdir(parents=True)
    hooks_file = hooks_dir / "hooks.json"
    hooks_file.write_text(json.dumps({"woltspace-inbox": {"cmd": "old"}, "custom": {"cmd": "keep"}}))
    os.chmod(hooks_file, 0o644)

    loc = native_adapters.prepare(tmp_path, "sess-1", "antigravity", "att-1", workdir=workdir)
    assert loc is not None
    assert loc["kind"] == "antigravity-agentapi"
    assert loc["attempt"] == "att-1"
    assert stat.S_IMODE(Path(loc["addr"]).stat().st_mode) == 0o700
    assert json.loads(hooks_file.read_text()) == {"custom": {"cmd": "keep"}}
    assert stat.S_IMODE(hooks_file.stat().st_mode) == 0o644

    # Unlinks hooks.json when woltspace-inbox was the only key
    hooks_file.write_text(json.dumps({"woltspace-inbox": {"cmd": "old"}}))
    native_adapters.prepare(tmp_path, "sess-1", "antigravity", "att-2", workdir=workdir)
    assert not hooks_file.exists()


def test_register_antigravity_from_env_validation_and_first_id_wins(tmp_path, monkeypatch):
    loc = native_adapters.prepare(tmp_path, "sess-1", "antigravity", "att-1")
    announced = []
    monkeypatch.setattr(native_adapters, "announce_ready", lambda att, kind="ready": announced.append((att, kind)))

    base_env = {
        "WOLTSPACE_NATIVE_DIR": loc["addr"],
        "WOLTSPACE_NATIVE_ATTEMPT": "att-1",
        "WOLTSPACE_NATIVE_KIND": "antigravity-agentapi",
        "ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:41234",
        "ANTIGRAVITY_CSRF_TOKEN": "tok-1",
        "ANTIGRAVITY_CONVERSATION_ID": UUID_A.upper(),
    }
    for k, v in base_env.items():
        monkeypatch.setenv(k, v)

    # Non-loopback address rejected
    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", "192.168.1.5:41234")
    assert native_adapters.register_antigravity_from_env() is False
    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", "localhost:0")
    assert native_adapters.register_antigravity_from_env() is False
    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", "[::1]:41234")

    # Valid registration writes 0600 ready.json and announces
    assert native_adapters.register_antigravity_from_env() is True
    ready_path = Path(loc["addr"]) / native_adapters.READY
    assert stat.S_IMODE(ready_path.stat().st_mode) == 0o600
    ready = json.loads(ready_path.read_text())
    assert ready == {
        "kind": "antigravity-agentapi",
        "attempt": "att-1",
        "session_id": UUID_A,
        "ls_address": "[::1]:41234",
        "csrf_token": "tok-1",
    }
    assert announced == [("att-1", "ready")]

    # Unchanged values: no-op, no extra announce
    assert native_adapters.register_antigravity_from_env() is False
    assert len(announced) == 1

    # Nested agy with different conversation id cannot hijack ready.json
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", UUID_B)
    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", "127.0.0.1:55555")
    assert native_adapters.register_antigravity_from_env() is False
    assert json.loads(ready_path.read_text())["session_id"] == UUID_A

    # Same conversation id with updated address/token updates and re-announces
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", UUID_A)
    monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "tok-2")
    assert native_adapters.register_antigravity_from_env() is True
    assert json.loads(ready_path.read_text())["csrf_token"] == "tok-2"
    assert len(announced) == 2

    # Retired dir refused
    native_adapters.retire(loc)
    monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "tok-3")
    assert native_adapters.register_antigravity_from_env() is False


def test_legacy_antigravity_hooks_kind_answers_pending_paste(tmp_path):
    attempt_dir = tmp_path / "legacy"
    attempt_dir.mkdir(mode=0o700)
    record = {
        "status": "running",
        "attempt": "att-old",
        "native": {"kind": "antigravity-hooks", "addr": str(attempt_dir), "attempt": "att-old"},
    }
    assert native_adapters.state(record) == ("pending", "paste", None)
    assert native_adapters.deliver(record, "check inbox") == ("pending", "paste")


def test_deliver_antigravity_pre_ready_policy(tmp_path):
    loc = native_adapters.prepare(tmp_path, "sess-1", "antigravity", "att-1")
    base = {"status": "running", "attempt": "att-1", "native": loc}

    # Within boot grace window -> not_ready_wait
    assert native_adapters.deliver({**base, "at": time.time()}, "hint") == ("pending", "not_ready_wait")
    # Pending boot prompt -> not_ready_wait even after grace
    assert native_adapters.deliver({**base, "at": 0, "pending_boot_prompt": "hi"}, "hint") == ("pending", "not_ready_wait")
    # Wake resume attempt within 120s grace -> not_ready_wait; past 120s -> pre_ready_paste
    assert native_adapters.deliver({**base, "at": time.time() - 20, "ag_wake_attempt": "att-1"}, "hint") == ("pending", "not_ready_wait")
    assert native_adapters.deliver({**base, "at": time.time() - 130, "ag_wake_attempt": "att-1"}, "hint") == ("pending", "pre_ready_paste")
    # Stale wake attempt (different attempt id) -> pre_ready_paste after 15s grace
    assert native_adapters.deliver({**base, "at": time.time() - 20, "ag_wake_attempt": "att-old"}, "hint") == ("pending", "pre_ready_paste")
    # Grace elapsed, no boot prompt, no wake flag -> pre_ready_paste
    assert native_adapters.deliver({**base, "at": time.time() - 60}, "hint") == ("pending", "pre_ready_paste")


def test_deliver_antigravity_agentapi_scrubbed_env_and_error_modes(tmp_path, monkeypatch):
    loc = native_adapters.prepare(tmp_path, "sess-1", "antigravity", "att-1")
    native_adapters._write_private(Path(loc["addr"]) / native_adapters.READY, {
        "kind": "antigravity-agentapi",
        "attempt": "att-1",
        "session_id": UUID_A,
        "ls_address": "127.0.0.1:41234",
        "csrf_token": "secret-csrf",
    })
    record = {"status": "running", "attempt": "att-1", "native": loc, "at": 0}
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "should-not-leak")
    monkeypatch.setattr(native_adapters.shutil, "which", lambda name: "/usr/local/bin/agy" if name == "agy" else None)

    seen = {}

    def fake_run(argv, **kwargs):
        seen["argv"] = argv
        seen["kwargs"] = kwargs
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(native_adapters.subprocess, "run", fake_run)
    assert native_adapters.deliver(record, "-leading-dash hint") == ("submitted", "agentapi")
    assert seen["argv"] == [
        "/usr/local/bin/agy", "agentapi", "send-message",
        "--title=Woltspace inbox", "--", UUID_A, "-leading-dash hint",
    ]
    assert seen["kwargs"]["stdin"] is subprocess.DEVNULL
    assert seen["kwargs"]["capture_output"] is True
    assert seen["kwargs"]["env"]["ANTIGRAVITY_LS_ADDRESS"] == "127.0.0.1:41234"
    assert seen["kwargs"]["env"]["ANTIGRAVITY_CSRF_TOKEN"] == "secret-csrf"
    assert "TELEGRAM_BOT_TOKEN" not in seen["kwargs"]["env"]

    # Non-zero exit -> failed (never paste)
    monkeypatch.setattr(
        native_adapters.subprocess, "run",
        lambda argv, **kw: subprocess.CompletedProcess(argv, 2, b"", b"err"),
    )
    assert native_adapters.deliver(record, "hint") == ("failed", "rc2")

    # Timeout -> unknown/timeout
    def raise_timeout(argv, **kw):
        raise subprocess.TimeoutExpired(argv, 1.0)
    monkeypatch.setattr(native_adapters.subprocess, "run", raise_timeout)
    assert native_adapters.deliver(record, "hint") == ("unknown", "timeout")


def test_antigravity_hint_stub_prints_empty_json():
    stub = LIB_DIR / "native" / "antigravity_hint.py"
    res = subprocess.run([sys.executable, str(stub)], input="{}", text=True, capture_output=True, check=True)
    assert res.stdout.strip() == "{}"


def test_backup_excludes_space_native(tmp_path):
    import tarfile

    assert ".space/native" in backup.EXCLUDED_PATH_SUFFIXES
    assert backup._path_excluded(".space/native")
    # Real backup archive excludes .space/native/<digest>/ready.json
    root = tmp_path / "lodge"
    ready = root / ".space" / "native" / "abcdef0123456789abcd" / "ready.json"
    ready.parent.mkdir(parents=True)
    ready.write_text(json.dumps({"csrf_token": "secret"}))
    (root / "woltspace.json").write_text("{}")
    out_dir = tmp_path / "backups"
    out_dir.mkdir()
    backup.create_backup(root, out_dir=out_dir)
    archive = next(out_dir.glob("*.tar.gz"))
    with tarfile.open(archive, "r:*") as tf:
        names = tf.getnames()
    assert any(n.endswith("woltspace.json") for n in names)
    assert not any(".space/native" in n for n in names)


def test_claim_native_accepts_antigravity_agentapi(tmp_path, monkeypatch):
    loc = native_adapters.prepare(tmp_path, "sess-1", "antigravity", "att-1")
    native_adapters._write_private(Path(loc["addr"]) / native_adapters.READY, {
        "kind": "antigravity-agentapi",
        "attempt": "att-1",
        "session_id": UUID_A,
        "ls_address": "127.0.0.1:41234",
        "csrf_token": "tok",
    })
    fresh = {"status": "running", "attempt": "att-1", "native": loc}
    claimed = []
    monkeypatch.setattr(sessions, "claim_native_id", lambda reg, live, wolt, rec, found: (claimed.append(found), "accepted")[1])
    assert inbox_wake._claim_native(object(), "sess-1", "wolt-a", fresh) == "accepted"
    assert claimed == [UUID_A]


def test_antigravity_resume_command_supports_i_prompt():
    cmd_plain = shlex.split(harnesses.build_command(
        "antigravity", "resume", session_name="pal-1", resume_id=UUID_A,
    ))
    assert "--conversation" in cmd_plain
    assert "-i" not in cmd_plain
    settings = json.loads(cmd_plain[cmd_plain.index("--settings") + 1])
    assert "statusLine" not in settings

    cmd_wake = shlex.split(harnesses.build_command(
        "antigravity", "resume", session_name="pal-1", resume_id=UUID_A, prompt="Fetch inbox",
    ))
    assert cmd_wake[cmd_wake.index("-i") + 1] == "Fetch inbox"


def test_prepare_session_command_ag_wake_attempt_flow_and_stale_clear(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "WOLTS_DIR", tmp_path)
    (tmp_path / "woltspace.json").write_text(json.dumps({"inbox": {"enabled": True, "native_hints": True}}))
    wolt_dir = tmp_path / "pal"
    wolt_dir.mkdir()
    reg = sessions.SessionRegistry(tmp_path)
    reg.create("pal-wake", wolt="pal", harness="antigravity", dir=str(wolt_dir))
    reg.update("pal-wake", wolt="pal", harness_session_id=UUID_A)

    # Full I1 flow: mark_launching(ag_wake_resume=True) -> prepare_session_command -> publish_runtime -> deliver
    monkeypatch.setattr(sessions, "_boot_teams", lambda data, budget: "[Your teams]\n- team 1 alpha\n[/Your teams]")
    att1 = sessions.mark_launching(reg, "pal-wake", "pal", "antigravity", "native", workdir=wolt_dir, ag_wake_resume=True)
    cmd = shlex.split(sessions.prepare_session_command("pal-wake", mode="resume", prompt=""))
    assert "-i" in cmd
    wake_text = cmd[cmd.index("-i") + 1]
    assert "woltspace inbox fetch" in wake_text
    assert wake_text.count("[Your teams]") == 1
    assert sessions.publish_runtime(reg, "pal-wake", "pal", att1, {"tmux": "pal-wake"}, status="running") is True
    published = reg.get("pal-wake", wolt="pal", check_alive=False)
    assert published.get("at")
    assert published.get("ag_wake_attempt") == att1
    assert not published.get("pending_boot_prompt")
    # At 20s (past 15s boot grace, within 120s wake grace): waits without pasting
    assert native_adapters.deliver({**published, "at": time.time() - 20}, "hint") == ("pending", "not_ready_wait")
    # Past 120s wake grace: falls back to pre_ready_paste
    assert native_adapters.deliver({**published, "at": time.time() - 130}, "hint") == ("pending", "pre_ready_paste")

    # Failed wake followed by plain resume clears ag_wake_attempt -> no -i
    sessions.mark_launching(reg, "pal-wake", "pal", "antigravity", "native", workdir=wolt_dir, ag_wake_resume=True)
    sessions.mark_launching(reg, "pal-wake", "pal", "antigravity", "native", workdir=wolt_dir, ag_wake_resume=False)
    cmd_plain = shlex.split(sessions.prepare_session_command("pal-wake", mode="resume", prompt=""))
    assert "-i" not in cmd_plain

    # N3: pending_boot_prompt suppresses -i even when ag_wake_attempt matches
    att3 = sessions.mark_launching(reg, "pal-wake", "pal", "antigravity", "native", workdir=wolt_dir, ag_wake_resume=True)
    reg.update("pal-wake", wolt="pal", pending_boot_prompt="old boot prompt")
    cmd_pending = shlex.split(sessions.prepare_session_command("pal-wake", mode="resume", prompt=""))
    assert "-i" not in cmd_pending
    assert att3


def test_woltspace_cli_registers_when_env_set_and_skips_import_when_unset(tmp_path):
    bin_woltspace = Path(__file__).resolve().parent.parent / "container" / "bin" / "woltspace"
    loc = native_adapters.prepare(tmp_path, "sess-cli", "antigravity", "att-cli")

    # Env unset: native_adapters is never imported
    probe_unset = (
        "import runpy, sys\n"
        "sys.argv = ['woltspace', '--help']\n"
        "try:\n"
        f"    runpy.run_path({str(bin_woltspace)!r}, run_name='__main__')\n"
        "except SystemExit:\n"
        "    pass\n"
        "assert 'native_adapters' not in sys.modules\n"
    )
    clean_env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(tmp_path)}
    subprocess.run([sys.executable, "-c", probe_unset], env=clean_env, check=True, capture_output=True)

    # Env set: writes 0600 ready.json before subcommand dispatch
    env_set = {
        **clean_env,
        "WOLTSPACE_NATIVE_DIR": loc["addr"],
        "WOLTSPACE_NATIVE_ATTEMPT": "att-cli",
        "WOLTSPACE_NATIVE_KIND": "antigravity-agentapi",
        "ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:41234",
        "ANTIGRAVITY_CSRF_TOKEN": "tok-cli",
        "ANTIGRAVITY_CONVERSATION_ID": UUID_A,
    }
    subprocess.run([sys.executable, str(bin_woltspace), "--help"], env=env_set, check=True, capture_output=True)
    ready = json.loads((Path(loc["addr"]) / native_adapters.READY).read_text())
    assert ready["session_id"] == UUID_A and ready["csrf_token"] == "tok-cli"


def test_lane_handles_pre_ready_paste_and_not_ready_wait(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "WOLTS_DIR", tmp_path)
    (tmp_path / "pal").mkdir()
    reg = sessions.SessionRegistry(tmp_path)
    reg.create("pal-1", wolt="pal", harness="antigravity", dir=str(tmp_path / "pal"))
    loc = native_adapters.prepare(tmp_path, "pal-1", "antigravity", "att-1")
    reg.update("pal-1", wolt="pal", status="running", attempt="att-1", inbox_adapter="native", native=loc, at=0)

    pasted, later_calls, answered = [], [], []
    fake_store = type("S", (), {
        "root": tmp_path,
        "wake_facts": lambda self, w, l: {"open": True, "queued": True, "unanswered": True, "senders": ["user"], "wake": {}},
        "high_water": lambda self, w: 1,
    })()
    monkeypatch.setattr(sessions, "resolve_active_session", lambda w, r=None: "pal-1")
    monkeypatch.setattr(inbox_wake, "_paste", lambda s, r, w, rec, l=None: (pasted.append(rec["attempt"]), ("submitted", "pasted"))[1])
    monkeypatch.setattr(inbox_wake, "_later", lambda root, w, l: (later_calls.append((w, l)), True)[1])
    monkeypatch.setattr(inbox_wake, "_answer", lambda *a, **kw: answered.append((a, kw)))
    monkeypatch.setattr(inbox_wake, "_rested", lambda *a, **kw: None)
    monkeypatch.setattr(inbox_wake, "_teams_shown", lambda *a, **kw: None)

    # 1. Grace elapsed -> pre_ready_paste -> calls _paste
    inbox_wake._lane(fake_store, reg, str(tmp_path), "pal", None, False, {}, {"upto": 1}, 0)
    assert pasted == ["att-1"] and not later_calls

    # 2. Wake attempt active within 120s grace -> not_ready_wait -> arms _later, does NOT paste
    pasted.clear()
    reg.update("pal-1", wolt="pal", ag_wake_attempt="att-1", at=time.time() - 20)
    inbox_wake._lane(fake_store, reg, str(tmp_path), "pal", None, False, {}, {"upto": 2}, 0)
    assert not pasted and later_calls == [("pal", None)]


def test_create_and_launch_passes_workdir_to_prune_hooks(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "WOLTS_DIR", tmp_path)
    (tmp_path / "woltspace.json").write_text(json.dumps({"inbox": {"enabled": True, "native_hints": True}}))
    wolt_dir = tmp_path / "pal"
    hooks_file = wolt_dir / ".agents" / "hooks.json"
    hooks_file.parent.mkdir(parents=True)
    hooks_file.write_text(json.dumps({"woltspace-inbox": {"cmd": "old"}}))
    reg = sessions.SessionRegistry(tmp_path)
    monkeypatch.setattr(sessions, "_tmux_spawn", lambda n, d, c: type("H", (), {"to_record": lambda self: {"tmux": n}})())
    target = sessions.SessionTarget.from_record({"wolt": "pal", "dir": str(wolt_dir)}, wolts_dir=tmp_path, fallback_wolt="pal")
    sessions._create_and_launch(reg, "pal-spawn", "pal", "antigravity", target, "hi", {})
    assert not hooks_file.exists()
