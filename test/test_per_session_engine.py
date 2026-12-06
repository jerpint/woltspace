"""Per-session engine & model overrides (issue #699).

Covers:
- Core start_session(..., harness, model) strict validation, alias handling,
  same-harness pin preservation, cross-harness pin drop (including freeform
  engines), unchanged wolt.json, and resume honoring recorded harness/model.
- Policy safety on host when configured lodge default `auto` is unsupported
  by the chosen engine (downgrade to prompt or refuse bypass-only engines).
- Spawn API (/sessions/new/lodge, /sessions/new/telegram, setup=whatsapp),
  CLI `woltspace session spawn --harness/--model`, _lodge_record, and session_board.
- Chat connectors: parse_engine_spec (first-'/' split), /new <wolt> precedence,
  /new <engine>, /new <wolt> <engine>, /new ? picker + neweng: callback,
  retaining chat state on launch failure, chosen-harness boot skill prefix,
  and engine display in /sessions + switch notices.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container"))
sys.path.insert(0, str(ROOT / "container" / "lib"))

import harnesses  # noqa: E402
import lodge_commands  # noqa: E402
import lodge_messages  # noqa: E402
import paths  # noqa: E402
import session_board  # noqa: E402
import sessions  # noqa: E402
from execution_policy import AutoGrantStore  # noqa: E402
from server import app as app_module  # noqa: E402
from session_targets import SessionTarget  # noqa: E402


def _make_wolt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str = "softie",
    *,
    wolt_type: str = "raccoon",
    harness: str = "claude",
    model: str = "fable",
) -> Path:
    wolts = tmp_path / "wolts"
    home = wolts / name
    (home / "wolt" / "site").mkdir(parents=True, exist_ok=True)
    cfg = {"name": name, "type": wolt_type}
    if harness:
        cfg["harness"] = harness
    if model:
        cfg["model"] = model
    (home / "wolt" / "wolt.json").write_text(json.dumps(cfg))
    monkeypatch.setattr(sessions, "WOLTS_DIR", wolts)
    monkeypatch.setattr(paths, "WOLTS_DIR", wolts)
    monkeypatch.setattr(app_module, "WOLTS_DIR", wolts)
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(wolts))
    monkeypatch.setattr(harnesses, "_engine_on_path", lambda binary: True)
    return wolts


async def _req(method: str, path: str, **kwargs):
    transport = httpx.ASGITransport(app=app_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost:7777") as client:
        return await client.request(method, path, **kwargs)


# ---------------------------------------------------------------------------
# Core start_session overrides & resume preservation
# ---------------------------------------------------------------------------

def test_model_only_override_keeps_default_and_next_spawn_returns(
    tmp_path, monkeypatch, fake_runtime
):
    wolts = _make_wolt(tmp_path, monkeypatch, "softie", harness="claude", model="fable")
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "external")
    before = (wolts / "softie" / "wolt" / "wolt.json").read_text()

    one_off = sessions.start_session(wolt="softie", model="opus")
    assert one_off["harness"] == "claude"
    assert one_off["model"] == "opus"

    # wolt.json was never touched; the next ordinary spawn is back on fable.
    assert (wolts / "softie" / "wolt" / "wolt.json").read_text() == before
    ordinary = sessions.start_session(wolt="softie")
    assert ordinary["harness"] == "claude"
    assert ordinary["model"] == "fable"


def test_same_harness_explicit_and_alias_preserve_wolt_pin(
    tmp_path, monkeypatch, fake_runtime
):
    _make_wolt(tmp_path, monkeypatch, "softie", harness="claude", model="fable")
    _make_wolt(tmp_path, monkeypatch, "gravy", wolt_type="beaver",
               harness="antigravity", model="gemini-4-neon-high")
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "host")

    same = sessions.start_session(wolt="softie", harness="claude")
    assert same["harness"] == "claude"
    assert same["model"] == "fable"

    alias = sessions.start_session(wolt="gravy", harness="agy")
    assert alias["harness"] == "antigravity"
    assert alias["model"] == "gemini-4-neon-high"


def test_cross_harness_drops_wolt_pin_including_freeform_engines(
    tmp_path, monkeypatch, fake_runtime
):
    _make_wolt(tmp_path, monkeypatch, "softie", wolt_type="raccoon",
               harness="claude", model="fable")
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "host")

    # Freeform engines must NOT inherit Claude's "fable" pin when no --model is passed.
    agy = sessions.start_session(wolt="softie", harness="antigravity")
    assert agy["harness"] == "antigravity"
    assert agy["model"] == harnesses.creature_model("antigravity", "raccoon")
    assert agy["model"] != "fable"

    oc = sessions.start_session(wolt="softie", harness="opencode")
    assert oc["harness"] == "opencode"
    assert oc["model"] == harnesses.creature_model("opencode", "raccoon")
    assert oc["model"] != "fable"

    # Explicit freeform model is honored.
    oc_explicit = sessions.start_session(
        wolt="softie", harness="opencode", model="openai/gpt-4.1"
    )
    assert oc_explicit["harness"] == "opencode"
    assert oc_explicit["model"] == "openai/gpt-4.1"


def test_explicit_invalid_harness_or_model_refused_before_recording(
    tmp_path, monkeypatch, fake_runtime
):
    wolts = _make_wolt(tmp_path, monkeypatch, "softie", harness="claude", model="fable")
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "external")

    with pytest.raises(sessions.InvalidEngine, match="unknown harness"):
        sessions.start_session(wolt="softie", harness="not-an-engine")

    with pytest.raises(sessions.InvalidEngine, match="unknown model"):
        sessions.start_session(wolt="softie", harness="codex", model="opus")

    assert sessions.SessionRegistry(wolts).list() == []


def test_resume_uses_recorded_engine_even_after_wolt_default_changes(
    tmp_path, monkeypatch, fake_runtime
):
    wolts = _make_wolt(tmp_path, monkeypatch, "softie", harness="claude", model="fable")
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "external")

    sibling = sessions.start_session(wolt="softie", harness="codex", model="gpt-5.6-luna")
    reg = sessions.SessionRegistry(wolts)
    reg.update(sibling["name"], wolt="softie", harness_session_id="codex-conv-123")

    # Later the wolt's default changes completely.
    (wolts / "softie" / "wolt" / "wolt.json").write_text(
        json.dumps({"name": "softie", "type": "raccoon", "harness": "claude", "model": "opus"})
    )

    cmd = sessions.prepare_session_command(sibling["name"], "resume")
    assert "wcodex" in cmd
    assert "resume codex-conv-123" in cmd
    assert "-m gpt-5.6-luna" in cmd


# ---------------------------------------------------------------------------
# Policy safety when configured `auto` is unsupported on host
# ---------------------------------------------------------------------------

def test_host_configured_auto_unsupported_downgrades_to_prompt_or_refuses_not_bypass(
    tmp_path, monkeypatch, fake_runtime
):
    wolts = _make_wolt(tmp_path, monkeypatch, "softie", harness="claude", model="fable")
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "host")
    (wolts / "woltspace.json").write_text(
        json.dumps({"sessions": {"default_execution_policy": "auto"}})
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    target = SessionTarget.resolve("softie", repo, wolts_dir=wolts)

    # Even WITH a host grant, configured Auto must NOT silently escalate to Bypass.
    AutoGrantStore(wolts).grant(target)

    # opencode offers Prompt and Bypass (not Auto) -> drops safely to Prompt.
    oc = sessions.start_session(wolt="softie", harness="opencode", workdir=repo)
    assert oc["execution_policy"]["mode"] == "prompt"
    assert oc["auto_grant"] is None

    # hermes offers Prompt and Bypass (not Auto) -> drops safely to Prompt.
    hm = sessions.start_session(wolt="softie", harness="hermes", workdir=repo)
    assert hm["execution_policy"]["mode"] == "prompt"

    # pi offers ONLY Bypass on host -> refused rather than escalating from Auto.
    with pytest.raises(harnesses.LevelNotOffered, match="pi does not offer Ask"):
        sessions.start_session(wolt="softie", harness="pi", workdir=repo)

    # Explicit bypass still works when granted, and is refused when ungranted.
    pi_ok = sessions.start_session(
        wolt="softie", harness="pi", workdir=repo, execution_policy="bypass"
    )
    assert pi_ok["execution_policy"]["mode"] == "bypass"

    AutoGrantStore(wolts).revoke(target)
    with pytest.raises(PermissionError, match="not approved"):
        sessions.start_session(
            wolt="softie", harness="pi", workdir=repo, execution_policy="bypass"
        )


def test_host_without_configured_default_keeps_existing_grant_behavior(
    tmp_path, monkeypatch, fake_runtime
):
    wolts = _make_wolt(tmp_path, monkeypatch, "softie", harness="claude", model="fable")
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "host")
    repo = tmp_path / "repo"
    repo.mkdir()

    # Ungranted -> prompt
    ungranted = sessions.start_session(wolt="softie", harness="opencode", workdir=repo)
    assert ungranted["execution_policy"]["mode"] == "prompt"

    # Granted with no lodge default -> bypass (unchanged ordinary behavior)
    AutoGrantStore(wolts).grant(SessionTarget.resolve("softie", repo, wolts_dir=wolts))
    granted = sessions.start_session(wolt="softie", harness="opencode", workdir=repo)
    assert granted["execution_policy"]["mode"] == "bypass"


# ---------------------------------------------------------------------------
# API, CLI, _lodge_record, and session_board
# ---------------------------------------------------------------------------

def test_lodge_spawn_api_passes_harness_model_and_maps_invalid_to_400(
    tmp_path, monkeypatch, fake_runtime
):
    wolts = _make_wolt(tmp_path, monkeypatch, "softie", harness="claude", model="fable")
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "external")

    ok = asyncio.run(_req("POST", "/sessions/new/lodge", json={
        "wolt": "softie", "harness": "codex", "model": "gpt-5.5",
    }))
    assert ok.status_code == 200
    body = ok.json()
    assert body["harness"] == "codex"
    assert body["model"] == "gpt-5.5"

    bad_harness = asyncio.run(_req("POST", "/sessions/new/lodge", json={
        "wolt": "softie", "harness": "bogus",
    }))
    assert bad_harness.status_code == 400
    assert "unknown harness" in bad_harness.json()["error"]

    bad_model = asyncio.run(_req("POST", "/sessions/new/lodge", json={
        "wolt": "softie", "harness": "codex", "model": "opus",
    }))
    assert bad_model.status_code == 400
    assert "unknown model" in bad_model.json()["error"]

    bad_type = asyncio.run(_req("POST", "/sessions/new/lodge", json={
        "wolt": "softie", "harness": ["codex"],
    }))
    assert bad_type.status_code == 400

    missing = asyncio.run(_req("POST", "/sessions/new/lodge", json={
        "wolt": "nobody", "harness": "codex",
    }))
    assert missing.status_code == 404

    # _lodge_record (/sessions?view=lodge) exposes harness and model.
    lodge_view = sessions.SessionRegistry(wolts).list_lodge_view()
    row = next(s for s in lodge_view["sessions"] if s["name"] == body["name"])
    assert row["harness"] == "codex"
    assert row["model"] == "gpt-5.5"


def test_whatsapp_setup_uses_chosen_harness_for_skill_prefix(tmp_path, monkeypatch):
    _make_wolt(tmp_path, monkeypatch, "softie", harness="claude", model="fable")
    import connector_registry
    monkeypatch.setattr(
        connector_registry, "spec",
        lambda name, root: type("Spec", (), {"launchable": True})(),
    )
    seen = {}

    def fake_start(**kwargs):
        seen.update(kwargs)
        return {"name": "softie-wa-123456", "wolt": "softie", "harness": kwargs.get("harness", "claude")}

    monkeypatch.setattr(app_module, "start_session", fake_start)
    resp = asyncio.run(_req("POST", "/sessions/new/lodge", json={
        "wolt": "softie", "setup": "whatsapp", "harness": "codex",
    }))
    assert resp.status_code == 200
    assert seen["harness"] == "codex"
    assert seen["prompt"].startswith("@woltspace-setup-whatsapp")


def test_cli_session_spawn_flags_and_unchanged_plain_stdout(tmp_path, monkeypatch):
    import http.server
    import threading

    received = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length))
            received.append(body)
            reply = json.dumps({
                "name": "softie-brisk-pine-9f4c12",
                "wolt": body["wolt"],
                "harness": body.get("harness", "claude"),
                "model": body.get("model", "fable"),
                "url": "https://lodge.example/tui?session=softie-brisk-pine-9f4c12",
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {
            "PATH": "/usr/bin:/bin",
            "WOLTSPACE_API": f"http://127.0.0.1:{port}",
            "WOLTSPACE_WOLT_NAME": "softie",
            "WOLTSPACE_WOLT_SESSION": "softie-parent-000001",
        }
        proc = subprocess.run(
            [sys.executable, str(ROOT / "container" / "bin" / "woltspace"),
             "session", "spawn", "softie", "--harness", "codex", "--model", "gpt-5.5"],
            input="audit app.py\n",
            text=True, capture_output=True, env=env, check=True,
        )
        assert proc.stdout.splitlines() == [
            "SESSION=softie-brisk-pine-9f4c12",
            "URL=https://lodge.example/tui?session=softie-brisk-pine-9f4c12",
        ]
        assert received[-1]["harness"] == "codex"
        assert received[-1]["model"] == "gpt-5.5"
        assert received[-1]["from_wolt"] == "softie"
        assert received[-1]["from_session"] == "softie-parent-000001"

        proc_json = subprocess.run(
            [sys.executable, str(ROOT / "container" / "bin" / "woltspace"),
             "session", "spawn", "softie", "--harness", "codex", "--json"],
            input="", text=True, capture_output=True, env=env, check=True,
        )
        parsed = json.loads(proc_json.stdout)
        assert parsed["harness"] == "codex"
        assert "model" not in received[-1]
    finally:
        server.shutdown()
        server.server_close()


def test_session_board_shows_engine_when_present():
    now = 1_800_000_000
    board = session_board.build([
        {
            "name": "softie-codex-111111", "wolt": "softie", "status": "running",
            "last_activity": now - 60, "created_at": now - 120,
            "adapter": "lodge", "harness": "codex", "model": "gpt-5.5",
            "title": "Audit", "summary": "checking routes", "described_at": now - 60,
        },
    ], "softie-parent-000001", now)
    assert board["rows"][0]["harness"] == "codex"
    assert board["rows"][0]["model"] == "gpt-5.5"
    assert board["rows"][0]["engine"] == "codex/gpt-5.5"
    rendered = session_board.render(board, now)
    assert 'running · 1m ago · lodge · codex/gpt-5.5 · softie-codex-111111 · "Audit": checking routes' in rendered


# ---------------------------------------------------------------------------
# Chat connectors: parse_engine_spec, /new, picker, notices, boot prompt
# ---------------------------------------------------------------------------

def test_parse_engine_spec_handles_aliases_models_and_freeform_slashes():
    assert harnesses.parse_engine_spec("codex") == ("codex", "")
    assert harnesses.parse_engine_spec("agy") == ("antigravity", "")
    assert harnesses.parse_engine_spec("opus") == ("claude", "opus")
    assert harnesses.parse_engine_spec("gpt-5.5") == ("codex", "gpt-5.5")
    assert harnesses.parse_engine_spec("opencode/openai/gpt-4o") == ("opencode", "openai/gpt-4o")
    assert harnesses.parse_engine_spec("pi/openrouter/anthropic/claude-3.7-sonnet") == (
        "pi", "openrouter/anthropic/claude-3.7-sonnet"
    )
    with pytest.raises(ValueError):
        harnesses.parse_engine_spec("claude/not-a-model")
    with pytest.raises(ValueError):
        harnesses.parse_engine_spec("nope")


def _chat_ports(wolts, sessions_list, state, spawn_calls, *, fail=False):
    def spawn(wolt, chat, harness="", model=""):
        spawn_calls.append((wolt, harness, model))
        if fail:
            raise RuntimeError("codex not installed")
        h = harness or next((w.get("harness") for w in wolts if w["name"] == wolt), "") or "claude"
        m = model or ("fable" if h == "claude" else "gpt-5.5")
        return {"name": f"{wolt}-fresh-000001", "wolt": wolt, "harness": h, "model": m}

    return lodge_commands.Ports(
        list_wolts=lambda: list(wolts),
        list_sessions=lambda: list(sessions_list),
        tunnel_url=lambda: "https://lodge.example",
        wolt_exists=lambda name: any(w["name"] == name for w in wolts),
        shown=lambda name: name,
        session_emoji=lambda name: "🦝",
        load_chat=lambda chat: dict(state),
        save_chat=lambda chat, new: (state.clear(), state.update(new)),
        forget_session=lambda name: None,
        kill_session=lambda name: True,
        spawn_session=spawn,
        dog_available=lambda: False,
        dog_name=lambda: "rex",
        fetch_apps=AsyncMock(return_value=[]),
        app_action=AsyncMock(return_value=True),
        release_hold=AsyncMock(return_value=True),
        idle_setting=AsyncMock(return_value=(200, {"idle_timeout_seconds": None})),
    )


def test_chat_new_shorthand_wolt_precedence_picker_and_failure_preserves_binding(monkeypatch):
    monkeypatch.setattr(harnesses, "_engine_on_path", lambda binary: True)
    wolts = [
        {"name": "softie", "type": "raccoon", "harness": "claude"},
        {"name": "codex", "type": "beaver", "harness": "codex"},  # wolt sharing engine name
    ]
    state = {"active_wolt": "softie", "active_session": "softie-orig-111111"}
    calls = []
    ports = _chat_ports(wolts, [], state, calls)

    # `/new codex` still spawns the wolt named `codex` (wolt name wins over engine).
    r = asyncio.run(lodge_commands.run_command(ports, 1, "new", ["codex"]))
    assert calls[-1] == ("codex", "", "")
    assert "new session for codex (codex/gpt-5.5)" in r.text

    # Switch back to softie; `/new opus` resolves unambiguously to claude/opus.
    state.update({"active_wolt": "softie", "active_session": "softie-orig-111111"})
    r2 = asyncio.run(lodge_commands.run_command(ports, 1, "new", ["opus"]))
    assert calls[-1] == ("softie", "claude", "opus")
    assert "new session for softie (claude/opus)" in r2.text

    # `/new softie codex` explicitly spawns softie on codex.
    r3 = asyncio.run(lodge_commands.run_command(ports, 1, "new", ["softie", "codex"]))
    assert calls[-1] == ("softie", "codex", "")
    assert "new session for softie (codex/gpt-5.5)" in r3.text

    # `/new ?` offers one-tap engine/model buttons and clicking one spawns + binds.
    picker = asyncio.run(lodge_commands.run_command(ports, 1, "new", ["?"]))
    actions = [c.action for row in picker.choices for c in row]
    assert "neweng:softie:claude/opus" in actions
    assert "neweng:softie:codex" in actions

    outcome = asyncio.run(lodge_commands.run_selection(ports, 1, "neweng:softie:claude/opus"))
    assert calls[-1] == ("softie", "claude", "opus")
    assert not outcome.ack.alert
    assert state["active_session"] == "softie-fresh-000001"

    # A launch failure keeps the existing active chat binding untouched.
    state.update({"active_wolt": "softie", "active_session": "softie-keep-999999"})
    failing_ports = _chat_ports(wolts, [], state, calls, fail=True)
    fail_out = asyncio.run(lodge_commands.run_selection(failing_ports, 1, "neweng:softie:codex"))
    assert fail_out.ack.alert is True
    assert "couldn't start session for softie" in fail_out.edit.text
    assert state == {"active_wolt": "softie", "active_session": "softie-keep-999999"}


def test_chat_sessions_and_switch_notices_show_engine():
    wolts = [{"name": "softie", "type": "raccoon", "harness": "claude"}]
    sess = [{
        "name": "softie-warm-creek-a1b2c3", "wolt": "softie",
        "alive": True, "status": "running", "last_activity": 100,
        "harness": "codex", "model": "gpt-5.5",
    }]
    state = {}
    ports = _chat_ports(wolts, sess, state, [])

    listing = lodge_commands.sessions_picker(ports, sess, "https://lodge.example", active=None)
    assert "codex/gpt-5.5" in listing.choices[0][0].label

    stalk = asyncio.run(lodge_commands.run_selection(ports, 1, "stalk:softie-warm-creek-a1b2c3"))
    assert "softie-warm-creek-a1b2c3, codex/gpt-5.5" in stalk.edit.text

    said = []
    mports = lodge_messages.MessagePorts(
        lodge=ports,
        say=AsyncMock(side_effect=lambda r: said.append(r.text)),
        message_session=lambda n, t: {"ok": True},
        frame=lambda t: t,
        resolve_live=lambda w: None,
        spawn_with_message=lambda w, t: {},
        wolt_exists=lambda w: True,
        creature_emoji=lambda w: "🦝",
        dog_available=lambda: False,
        ask_dog=AsyncMock(),
        remember_user=lambda t: None,
        remember_delivery=lambda n: None,
        log=lambda *a: None,
        log_error=lambda *a: None,
    )
    asyncio.run(lodge_messages.say_switch(mports, {}, "softie", "softie-warm-creek-a1b2c3"))
    assert "softie-warm-creek-a1b2c3, codex/gpt-5.5" in said[0]


def test_chat_lodge_start_chat_prompt_uses_overridden_harness(tmp_path, monkeypatch):
    import chat_lodge
    import connector_registry

    _make_wolt(tmp_path, monkeypatch, "softie", harness="claude", model="fable")
    spec = connector_registry.spec("telegram")
    lodge = chat_lodge.ChatLodge(spec, owners=("1",))
    assert lodge._start_chat_prompt("softie").startswith("/woltspace-start-chat")
    assert lodge._start_chat_prompt("softie", harness="codex").startswith("@woltspace-start-chat")
    assert lodge._start_chat_prompt("softie", harness="pi").startswith("/skill:woltspace-start-chat")


def test_sibling_acceptance_spawn_reply_resume_and_ordinary_default(
    tmp_path, monkeypatch, fake_runtime
):
    """End-to-end Story 2 acceptance: spawn different-engine sibling, route an
    exact-session reply back to parent, resume sibling with recorded engine
    after default changes, then spawn ordinary session on original default."""
    import inbox

    wolts = _make_wolt(tmp_path, monkeypatch, "softie", harness="claude", model="fable")
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "external")

    # 1. Parent starts on default (claude/fable)
    parent = sessions.start_session(wolt="softie")
    assert (parent["harness"], parent["model"]) == ("claude", "fable")

    # 2. Parent spawns a Codex sibling of itself via /sessions/new/lodge
    resp = asyncio.run(_req("POST", "/sessions/new/lodge", json={
        "wolt": "softie",
        "harness": "codex",
        "model": "gpt-5.5",
        "from_wolt": "softie",
        "from_session": parent["name"],
        "prompt": "Audit app.py",
    }))
    assert resp.status_code == 200
    sibling = resp.json()
    assert (sibling["harness"], sibling["model"]) == ("codex", "gpt-5.5")
    assert sibling["name"] != parent["name"]

    # Sibling's opening prompt carries exact-session reply instructions to parent.
    reg = sessions.SessionRegistry(wolts)
    sib_rec = reg.get(sibling["name"], check_alive=False)
    assert parent["name"] in sib_rec["prompt"]

    # 3. Sibling sends an exact-session inbox reply targeted at parent's session.
    from inbox_support import limits
    store = inbox.Store(wolts, limits(name_chars=64))
    parent_token = store.grant(parent["name"], "softie")
    sib_token = store.grant(sibling["name"], "softie")
    assert parent_token and sib_token
    sent = store.send(sib_token, "softie", "sibling-reply-1", "audit done", session=parent["name"])
    # Sibling cannot steal mail addressed to parent; parent receives it directly.
    assert store.fetch(sib_token) is None
    delivery = store.fetch(parent_token)
    assert delivery is not None and delivery.seq == sent.seq and delivery.body == "audit done"

    # 4. Resume sibling uses recorded codex/gpt-5.5 even after wolt.json changes.
    reg.update(sibling["name"], wolt="softie", harness_session_id="codex-sib-42")
    (wolts / "softie" / "wolt" / "wolt.json").write_text(
        json.dumps({"name": "softie", "type": "raccoon", "harness": "claude", "model": "fable"})
    )
    resume_cmd = sessions.prepare_session_command(sibling["name"], "resume")
    assert "wcodex" in resume_cmd
    assert "resume codex-sib-42" in resume_cmd
    assert "-m gpt-5.5" in resume_cmd

    # 5. Next ordinary spawn returns to original default (claude/fable).
    ordinary = sessions.start_session(wolt="softie")
    assert (ordinary["harness"], ordinary["model"]) == ("claude", "fable")


def test_wolt_named_pick_still_works_with_slash_new():
    wolts = [
        {"name": "softie", "type": "raccoon", "harness": "claude"},
        {"name": "pick", "type": "beaver", "harness": "claude"},
    ]
    state = {"active_wolt": "softie", "active_session": "softie-orig-111111"}
    calls = []
    ports = _chat_ports(wolts, [], state, calls)

    r = asyncio.run(lodge_commands.run_command(ports, 1, "new", ["pick"]))
    assert calls[-1] == ("pick", "", "")
    assert "new session for pick" in r.text

    # `?` still opens the picker for both `/new ?` and `/new pick ?`.
    p = asyncio.run(lodge_commands.run_command(ports, 1, "new", ["pick", "?"]))
    assert p.choices and any(c.action.startswith("neweng:pick:") for row in p.choices for c in row)


def test_bot_core_list_sessions_preserves_harness_and_model_for_connectors(
    tmp_path, monkeypatch, fake_runtime
):
    """Production bot.core.list_sessions() must keep harness/model so /sessions
    and switch notices actually show the engine in real connector use."""
    import bot.core as bot_core

    wolts = _make_wolt(tmp_path, monkeypatch, "softie", harness="claude", model="fable")
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "external")
    reg = sessions.SessionRegistry(wolts)
    monkeypatch.setattr(bot_core, "registry", reg)
    monkeypatch.setattr(bot_core, "get_tunnel_url", lambda: "https://lodge.example")

    started = sessions.start_session(wolt="softie", harness="codex", model="gpt-5.5")
    monkeypatch.setattr(sessions, "sessions_with_agent_process", lambda *a, **kw: {started["name"]})
    listed = bot_core.list_sessions()
    row = next(s for s in listed if s["name"] == started["name"])
    assert row["wolt"] == "softie"
    assert row["harness"] == "codex"
    assert row["model"] == "gpt-5.5"
    assert row["alive"] is True

    ports = _chat_ports(
        [{"name": "softie", "type": "raccoon", "harness": "claude"}],
        listed, {}, [],
    )
    picker = lodge_commands.sessions_picker(ports, listed, "https://lodge.example", active=None)
    assert f"{started['name']} · codex/gpt-5.5" in picker.choices[0][0].label


def test_chat_lodge_handle_releases_held_mail_for_engine_override_and_picker(
    tmp_path, monkeypatch
):
    """ChatLodge.handle releases held mail to the actual wolt & session started
    for both `/new <engine>` and `neweng:` picker taps, and leaves held mail
    alone when opening `/new ?` or when spawn fails."""
    import time
    import chat_lodge
    import connector_registry
    import held_messages
    import inbox
    import inbox_wake
    import lodge_db

    wolts = _make_wolt(tmp_path, monkeypatch, "softie", harness="claude", model="fable")
    _make_wolt(tmp_path, monkeypatch, "beta", harness="claude", model="sonnet")
    (wolts / "woltspace.json").write_text(json.dumps({"inbox": {"enabled": True}}))
    monkeypatch.setattr(chat_lodge, "list_wolts", lambda: [
        {"name": "softie", "type": "raccoon", "harness": "claude"},
        {"name": "beta", "type": "beaver", "harness": "claude"},
    ])
    monkeypatch.setattr(chat_lodge, "list_sessions", lambda: [])
    monkeypatch.setattr(chat_lodge, "get_tunnel_url", lambda: "https://lodge.example")
    monkeypatch.setattr(chat_lodge, "dog_available", lambda: False)
    monkeypatch.setattr(inbox_wake, "notify_admitted", lambda *a, **kw: None)

    spec = connector_registry.spec("telegram")
    side = chat_lodge.ChatLodge(spec, owners=("111",))

    class _Out:
        def __init__(self):
            self.said, self.acks, self.edits = [], [], []
        async def say(self, reply): self.said.append(reply)
        async def ack(self, ack): self.acks.append(ack)
        async def edit(self, reply): self.edits.append(reply)

    chat = side.chat({"chat_id": "42"})
    route = {"chat_id": "42"}
    reg = sessions.SessionRegistry(wolts)

    def _hold(key: str, text: str) -> None:
        with lodge_db.write(wolts) as conn:
            held_messages.hold(conn, "telegram", chat, "111", key, text, time.time())

    def _pending():
        with lodge_db.write(wolts) as conn:
            rows = conn.execute(
                "SELECT event_id, text FROM pending_messages WHERE id=? AND state='pending' ORDER BY event_id",
                (f"telegram:{chat}",),
            ).fetchall()
            return [(r["event_id"], r["text"]) for r in rows]

    # 1. `/new ?` only opens the picker -> held mail stays held.
    side._save_chat_state(chat, {"active_wolt": "softie", "active_session": "softie-old-000001"})
    _hold("m-picker", "hold while picking")
    out = _Out()
    asyncio.run(side.handle(
        {"kind": "command", "sender": "111", "route": route, "body": {"name": "new", "args": ["?"]}},
        out,
    ))
    assert _pending() == [("m-picker", "hold while picking")]

    # 2. Failed `neweng:` tap leaves held mail pending and active binding intact.
    def fail_spawn(*a, **kw):
        raise RuntimeError("engine missing")
    monkeypatch.setattr(side, "_spawn_session", fail_spawn)
    out = _Out()
    asyncio.run(side.handle(
        {"kind": "selection", "sender": "111", "route": route, "body": {"action": "neweng:softie:codex"}},
        out,
    ))
    assert _pending() == [("m-picker", "hold while picking")]
    assert side._load_chat_state(chat)["active_session"] == "softie-old-000001"

    # 3. Successful `neweng:` tap spawns softie session & releases held mail to softie + that session.
    counter = [0]
    def ok_spawn(wolt, chat_id, prompt="", *, harness="", model=""):
        counter[0] += 1
        sname = f"{wolt}-new-a{counter[0]:05d}"
        reg.create(sname, wolt=wolt, harness=harness or "claude", model=model or "fable")
        return {"name": sname, "wolt": wolt, "harness": harness or "claude", "model": model or "fable"}
    monkeypatch.setattr(side, "_spawn_session", ok_spawn)

    out = _Out()
    asyncio.run(side.handle(
        {"kind": "selection", "sender": "111", "route": route, "body": {"action": "neweng:softie:claude/opus"}},
        out,
    ))
    assert _pending() == []
    s1 = side._load_chat_state(chat)["active_session"]
    assert s1 == "softie-new-a00001"
    store = inbox.Store(wolts, inbox.LIMITS)
    tok1 = store.grant(s1, "softie")
    d1 = store.fetch(tok1)
    assert d1 is not None and "hold while picking" in d1.body
    store.ack(tok1, d1.seq, d1.claim)

    # 4. `/new opus` with softie active releases held mail to `softie` (NOT `opus`) & the new session!
    _hold("m-shorthand", "after limit hit")
    out = _Out()
    asyncio.run(side.handle(
        {"kind": "command", "sender": "111", "route": route, "body": {"name": "new", "args": ["opus"]}},
        out,
    ))
    assert _pending() == []
    s2 = side._load_chat_state(chat)["active_session"]
    assert s2 == "softie-new-a00002"
    tok2 = store.grant(s2, "softie")
    d2 = store.fetch(tok2)
    assert d2 is not None and "after limit hit" in d2.body
    store.ack(tok2, d2.seq, d2.claim)

    # 5. Binding moves during out.say/ack:
    #    - `/new ?` must STILL not release held mail even if chat binding changes mid-say.
    #    - `/new opus` must release to the exact spawned session (not the drifted binding).
    #    - `neweng:` tap must release to the exact spawned session (not the drifted binding).
    class _DriftingOut(_Out):
        def __init__(self, *, fail=False):
            super().__init__()
            self.fail = fail

        async def say(self, reply):
            await super().say(reply)
            side._save_chat_state(chat, {"active_wolt": "beta", "active_session": "beta-drift-999999"})
            if self.fail:
                raise RuntimeError("transport hiccup on say")

        async def ack(self, ack):
            await super().ack(ack)
            side._save_chat_state(chat, {"active_wolt": "beta", "active_session": "beta-drift-999999"})
            if self.fail:
                raise RuntimeError("transport hiccup on ack")

    reg.create("beta-drift-999999", wolt="beta", harness="claude", model="sonnet")
    beta_tok = store.grant("beta-drift-999999", "beta")

    side._save_chat_state(chat, {"active_wolt": "softie", "active_session": s2})
    _hold("m-drift-pick", "still waiting during picker")
    asyncio.run(side.handle(
        {"kind": "command", "sender": "111", "route": route, "body": {"name": "new", "args": ["?"]}},
        _DriftingOut(),
    ))
    assert _pending() == [("m-drift-pick", "still waiting during picker")]
    assert store.fetch(beta_tok) is None

    side._save_chat_state(chat, {"active_wolt": "softie", "active_session": s2})
    asyncio.run(side.handle(
        {"kind": "command", "sender": "111", "route": route, "body": {"name": "new", "args": ["opus"]}},
        _DriftingOut(),
    ))
    assert _pending() == []
    assert store.fetch(beta_tok) is None
    tok3 = store.grant("softie-new-a00003", "softie")
    d3 = store.fetch(tok3)
    assert d3 is not None and "still waiting during picker" in d3.body
    store.ack(tok3, d3.seq, d3.claim)

    # 6. Outbound failure (out.say / out.ack raising) after a successful spawn still releases held mail.
    side._save_chat_state(chat, {"active_wolt": "softie", "active_session": "softie-new-a00003"})
    _hold("m-fail-say", "deliver despite say error")
    with pytest.raises(RuntimeError, match="transport hiccup on say"):
        asyncio.run(side.handle(
            {"kind": "command", "sender": "111", "route": route, "body": {"name": "new", "args": ["opus"]}},
            _DriftingOut(fail=True),
        ))
    assert _pending() == []
    assert store.fetch(beta_tok) is None
    tok4 = store.grant("softie-new-a00004", "softie")
    d4 = store.fetch(tok4)
    assert d4 is not None and "deliver despite say error" in d4.body
    store.ack(tok4, d4.seq, d4.claim)

    side._save_chat_state(chat, {"active_wolt": "softie", "active_session": "softie-new-a00004"})
    _hold("m-fail-ack", "deliver despite ack error")
    with pytest.raises(RuntimeError, match="transport hiccup on ack"):
        asyncio.run(side.handle(
            {"kind": "selection", "sender": "111", "route": route,
             "body": {"action": "neweng:softie:claude/opus"}},
            _DriftingOut(fail=True),
        ))
    assert _pending() == []
    assert store.fetch(beta_tok) is None
    tok5 = store.grant("softie-new-a00005", "softie")
    d5 = store.fetch(tok5)
    assert d5 is not None and "deliver despite ack error" in d5.body
    store.ack(tok5, d5.seq, d5.claim)

    # 7. Bare `/new` (no args) starts a fresh session while leaving pending held mail untouched.
    side._save_chat_state(chat, {"active_wolt": "softie", "active_session": "softie-new-a00005"})
    _hold("m-bare-new", "kept pending on bare /new")
    out = _Out()
    asyncio.run(side.handle(
        {"kind": "command", "sender": "111", "route": route, "body": {"name": "new", "args": []}},
        out,
    ))
    assert side._load_chat_state(chat)["active_session"] == "softie-new-a00006"
    assert _pending() == [("m-bare-new", "kept pending on bare /new")]
    tok6 = store.grant("softie-new-a00006", "softie")
    assert store.fetch(tok6) is None
