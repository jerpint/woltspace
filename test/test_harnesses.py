"""Harness table tests — build_command spellings and harness field plumbing.

Usage: uv run --extra test pytest test/test_harnesses.py -v
"""

import json
import re
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "container" / "lib"))

import harnesses  # noqa: E402
from harnesses import LevelNotOffered  # noqa: E402
from harnesses import (
    DEFAULT_HARNESS,
    HARNESSES,
    build_command,
    creature_model,
    is_valid_model,
    model_catalog,
    resolve_harness,
    resolve_model,
    tier_default_model,
)


class TestResolveHarness:
    def test_empty_falls_back_to_default(self):
        assert resolve_harness("") == "claude"
        assert resolve_harness(None) == "claude"

    def test_unknown_falls_back_to_default(self):
        assert resolve_harness("winamp") == "claude"

    def test_known_passes_through(self):
        assert resolve_harness("claude") == "claude"
        assert resolve_harness("pi") == "pi"


class TestCreatureModel:
    def test_claude_tiers(self):
        assert creature_model("claude", "raccoon") == "opus"
        assert creature_model("claude", "beaver") == "sonnet"
        assert creature_model("claude", "otter") == "haiku"
        assert creature_model("claude", "wolf") == "sonnet"

    def test_no_creature_is_none(self):
        assert creature_model("claude", "") is None
        assert creature_model("claude", None) is None

    def test_unknown_creature_is_none(self):
        assert creature_model("claude", "capybara") is None


class TestBuildCommandClaude:
    """The generated commands must match the historical wclaude invocations."""

    def test_spawn(self):
        cmd = build_command(
            "claude", "spawn",
            session_id="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            session_name="testwolt-chompy-dam-abc123",
            model="opus",
            prompt="hey testwolt",
        )
        assert "wclaude" in cmd
        assert "--dangerously-skip-permissions" in cmd
        assert "--session-id a1b2c3d4-e5f6-7890-abcd-ef1234567890" in cmd
        assert "--name testwolt-chompy-dam-abc123" in cmd
        assert "--model opus" in cmd
        assert cmd.endswith("'hey testwolt'")

    def test_resume(self):
        cmd = build_command(
            "claude", "resume",
            resume_id="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            model="opus",
            prompt="continue",
        )
        assert "--resume a1b2c3d4-e5f6-7890-abcd-ef1234567890" in cmd
        assert "--model opus" in cmd
        assert "--session-id" not in cmd

    def test_resume_without_id_omits_flag(self):
        cmd = build_command("claude", "resume", model="opus")
        assert "--resume" not in cmd
        assert "--dangerously-skip-permissions" in cmd

    def test_prompt_policy_keeps_normal_approvals(self):
        cmd = build_command("claude", "spawn", execution_policy="prompt")
        assert "--dangerously-skip-permissions" not in cmd

    def test_login(self):
        cmd = build_command("claude", "login")
        assert cmd.endswith("wclaude /login")
        assert "--dangerously-skip-permissions" not in cmd

    def test_prompt_is_shell_quoted(self):
        cmd = build_command("claude", "spawn", prompt='say "hi"; rm -rf /')
        assert "'say \"hi\"; rm -rf /'" in cmd

    def test_unknown_mode_raises(self):
        with pytest.raises(ValueError, match="unknown mode"):
            build_command("claude", "teleport")

    def test_unknown_harness_uses_default(self):
        assert build_command("winamp", "login") == build_command("claude", "login")


class TestBuildCommandCodex:
    """Verified against codex-cli 0.144 — see wcodex + harness plan."""

    @pytest.fixture(autouse=True)
    def _codex_has_no_daemon(self, monkeypatch):
        monkeypatch.setattr(harnesses, "_codex_no_daemon", True)

    def test_spawn_and_resume_skip_shared_daemon(self):
        """Each session runs its own codex, never the shared app-server daemon.

        Tools run by the shared daemon inherit the environment of the session
        that started it (wrong WOLTSPACE_WOLT_SESSION), and a daemon restart
        reloads threads without the bypass flag (no network).
        """
        spawn = build_command("codex", "spawn", prompt="x")
        resume = build_command(
            "codex", "resume",
            resume_id="a1b2c3d4-e5f6-7890-abcd-ef1234567890", prompt="x",
        )
        assert "--no-daemon" in spawn.split()
        assert "--no-daemon" in resume.split()

    def test_old_codex_without_daemon_gets_no_flag(self, monkeypatch):
        monkeypatch.setattr(harnesses, "_codex_no_daemon", False)
        assert "--no-daemon" not in build_command("codex", "spawn", prompt="x")

    def test_no_daemon_probe_reads_codex_help(self, monkeypatch):
        monkeypatch.setattr(harnesses, "_codex_no_daemon", None)
        fake = type("R", (), {"stdout": "  --no-alt-screen\n  --no-daemon\n"})()
        with patch.object(harnesses.subprocess, "run", return_value=fake) as run:
            assert harnesses.codex_supports_no_daemon() is True
            assert harnesses.codex_supports_no_daemon() is True
        assert run.call_count == 1

    def test_no_daemon_probe_failure_keeps_previous_command(self, monkeypatch):
        """Unknown codex: no flag, i.e. exactly the command main built."""
        monkeypatch.setattr(harnesses, "_codex_no_daemon", None)
        with patch.object(harnesses.subprocess, "run", side_effect=OSError):
            assert harnesses.codex_supports_no_daemon() is False

    def test_spawn(self):
        cmd = build_command("codex", "spawn", prompt="hey testwolt")
        assert "wcodex" in cmd
        assert "--dangerously-bypass-approvals-and-sandbox" in cmd
        assert cmd.endswith("'hey testwolt'")
        # codex can't preset a session id — flag must never appear
        cmd_with_id = build_command("codex", "spawn", session_id="abc", prompt="x")
        assert "--session-id" not in cmd_with_id

    def test_spawn_with_model(self):
        cmd = build_command("codex", "spawn", model="gpt-5-codex", prompt="x")
        assert "-m gpt-5-codex" in cmd

    def test_resume_with_id(self):
        cmd = build_command(
            "codex", "resume",
            resume_id="a1b2c3d4-e5f6-7890-abcd-ef1234567890", prompt="continue",
        )
        assert "resume a1b2c3d4-e5f6-7890-abcd-ef1234567890" in cmd
        assert "--dangerously-bypass-approvals-and-sandbox" in cmd
        assert cmd.endswith("continue")

    def test_resume_without_id_falls_back_to_fresh(self):
        """No stored id → fresh session, never --last (wrong under concurrency)."""
        cmd = build_command("codex", "resume", prompt="continue")
        assert " resume" not in cmd
        assert "--last" not in cmd

    def test_login_uses_device_auth(self):
        cmd = build_command("codex", "login")
        assert cmd.endswith("login --device-auth")

    def test_prompt_policy_keeps_normal_sandbox(self):
        cmd = build_command("codex", "spawn", execution_policy={"mode": "prompt", "isolation": "host"})
        assert "--dangerously-bypass-approvals-and-sandbox" not in cmd

    def test_codex_tier_models(self):
        """Mapped from the live /model picker (2026-07 lineup)."""
        assert creature_model("codex", "raccoon") == "gpt-5.5"
        assert creature_model("codex", "beaver") == "gpt-5.6-terra"
        assert creature_model("codex", "otter") == "gpt-5.6-luna"


class TestGuardPasteText:
    """_guard_paste_text is a pure no-op unless the harness opts in."""

    def test_claude_untouched(self):
        from sessions import _guard_paste_text
        multiline = "[message from x, session=y]\nbody\nReply with: ..."
        # claude is paste-aware: keep newlines, no slash guard
        assert _guard_paste_text("claude", multiline) == multiline
        assert _guard_paste_text("claude", "/skill") == "/skill"

    def test_codex_untouched(self):
        from sessions import _guard_paste_text
        assert _guard_paste_text("codex", "a\nb") == "a\nb"

    def test_opencode_keeps_newlines_and_space_guards(self):
        from sessions import _guard_paste_text
        # OpenCode 2 keeps the newlines of a bracketed paste
        assert _guard_paste_text("opencode", "[from x]\nbody") == "[from x]\nbody"
        # a leading slash gets a space so it doesn't open the command palette
        assert _guard_paste_text("opencode", "/woltspace:create-wolt") == " /woltspace:create-wolt"


class TestBuildCommandOpencode:
    """Verified against opencode 2.4.5."""

    def test_spawn_has_auto_and_model_but_never_prompt(self):
        """The TUI dispatches --prompt before model resolution (wrong model)
        and a leading "/" strands in its command palette — boot prompts go
        via deliver_boot_prompt instead, so the command must not carry one."""
        cmd = build_command("opencode", "spawn", model="openai/gpt-4o", prompt="hey")
        assert "wopencode" in cmd
        # --auto = full permissions, no approval prompts (like all other wolts)
        assert "--auto" in cmd
        assert "--model openai/gpt-4o" in cmd
        assert "--prompt" not in cmd
        # opencode can't preset a session id at spawn
        assert "--session" not in build_command("opencode", "spawn", session_id="x")

    def test_resume_uses_session_flag_and_auto_and_no_prompt(self):
        cmd = build_command("opencode", "resume", resume_id="ses_abc",
                            model="openai/gpt-4o", prompt="continue")
        assert "--auto" in cmd
        assert "--session ses_abc" in cmd
        assert "--prompt" not in cmd

    def test_login_is_auth_login(self):
        assert build_command("opencode", "login").endswith("auth login")

    def test_prompt_policy_omits_auto(self):
        cmd = build_command("opencode", "spawn", execution_policy="prompt")
        assert "--auto" not in cmd


class TestBuildCommandPi:
    """Command contract for the experimental Pi adapter (benched on 1.1.0)."""

    SESSION_ID = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"

    def test_spawn_uses_owned_session_id_name_model_and_prompt(self):
        cmd = build_command(
            "pi", "spawn", session_id=self.SESSION_ID,
            session_name="testwolt-chompy-dam-abc123",
            model="openrouter/auto", prompt="hey testwolt",
        )
        assert "wpi" in cmd
        # Never trust the working folder: a cloned repo's .pi/extensions
        # would run as code.
        assert "--no-approve" in cmd
        assert " --approve" not in cmd
        assert f"--session-id {self.SESSION_ID}" in cmd
        assert "--name testwolt-chompy-dam-abc123" in cmd
        assert "--model openrouter/auto" in cmd
        assert cmd.endswith("'hey testwolt'")

    def test_resume_uses_exact_session_not_picker_or_continue(self):
        cmd = build_command(
            "pi", "resume", resume_id=self.SESSION_ID,
            model="openrouter/auto", prompt="continue",
        )
        assert f"--session {self.SESSION_ID}" in cmd
        assert "--session-id" not in cmd
        assert "--continue" not in cmd
        assert "--resume" not in cmd

    def test_resume_without_id_never_guesses(self):
        cmd = build_command("pi", "resume", prompt="continue")
        assert "--session" not in cmd
        assert "--continue" not in cmd
        assert "--resume" not in cmd

    def test_login_opens_plain_tui(self):
        cmd = build_command("pi", "login")
        assert cmd.endswith("wpi")
        assert "/login" not in cmd

    def test_prompt_is_shell_quoted(self):
        cmd = build_command("pi", "spawn", prompt='say "hi"; rm -rf /')
        assert "'say \"hi\"; rm -rf /'" in cmd

    def test_unknown_mode_raises(self):
        with pytest.raises(ValueError, match="unknown mode"):
            build_command("pi", "teleport")

    def test_openrouter_defaults(self):
        assert creature_model("pi", "raccoon") == "openrouter/anthropic/claude-sonnet-5.5"
        assert creature_model("pi", "beaver") == "openrouter/anthropic/claude-sonnet-5.5"
        assert creature_model("pi", "otter") == "openrouter/anthropic/claude-haiku-5.5"


class TestBuildCommandHermes:
    """Command contract for the experimental Hermes adapter (benched on 0.19.0)."""

    def test_spawn_is_chat_with_provider_and_model_split(self):
        cmd = build_command(
            "hermes", "spawn", model="openrouter/anthropic/claude-haiku-5.5",
            prompt="never on the cli", execution_policy="auto",
        )
        assert "whermes chat" in cmd
        assert "--provider openrouter -m anthropic/claude-haiku-5.5" in cmd
        assert "--yolo" in cmd
        # The boot prompt is pasted after boot, never passed on the CLI.
        assert "never on the cli" not in cmd

    def test_ask_first_policy_keeps_hermes_approvals(self):
        cmd = build_command("hermes", "spawn", execution_policy="prompt")
        assert "--yolo" not in cmd

    def test_bare_model_lets_hermes_pick_the_provider(self):
        cmd = build_command("hermes", "spawn", model="hermes-4")
        assert "-m hermes-4" in cmd
        assert "--provider" not in cmd

    def test_resume_uses_exact_id(self):
        cmd = build_command("hermes", "resume", resume_id="20261010_135923_86e360")
        assert "--resume 20261010_135923_86e360" in cmd
        assert "--continue" not in cmd

    def test_resume_without_id_never_guesses(self):
        cmd = build_command("hermes", "resume")
        assert "--resume" not in cmd
        assert "--continue" not in cmd

    def test_unknown_mode_raises(self):
        with pytest.raises(ValueError, match="unknown mode"):
            build_command("hermes", "teleport")

    def test_boot_prompt_goes_through_paste(self):
        from harnesses import get_harness
        entry = get_harness("hermes")
        assert entry["prompt_via_paste"] is True
        assert entry["tui_ready_marker"]
        assert entry["preset_session_id"] is False


class TestHermesDiscovery:
    """Session-id discovery from <wolt>/.hermes/state.db."""

    def _db(self, tmp_path, monkeypatch, rows):
        import sqlite3
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        home = tmp_path / "testwolt" / ".hermes"
        home.mkdir(parents=True)
        conn = sqlite3.connect(home / "state.db")
        conn.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, "
                     "source TEXT NOT NULL, started_at REAL NOT NULL, cwd TEXT)")
        conn.executemany(
            "INSERT INTO sessions (id, source, started_at, cwd) VALUES (?, 'cli', ?, ?)",
            rows,
        )
        conn.commit()
        conn.close()
        return str(tmp_path / "testwolt")

    def _discover(self, data, since, taken=None):
        from harnesses import _hermes_discover_session_id
        return _hermes_discover_session_id(data, since, taken)

    def test_ignores_sessions_from_before_the_spawn(self, tmp_path, monkeypatch):
        home = self._db(tmp_path, monkeypatch, [("old", 100.0, "")])
        assert self._discover({"wolt": "testwolt", "dir": home}, 200.0) is None

    def test_never_claims_a_session_in_another_dir(self, tmp_path, monkeypatch):
        home = self._db(tmp_path, monkeypatch, [("other", 210.0, "/elsewhere")])
        assert self._discover({"wolt": "testwolt", "dir": home}, 200.0) is None

    def test_cwd_match_survives_a_symlinked_path(self, tmp_path, monkeypatch):
        real = self._db(tmp_path, monkeypatch, [])
        link = tmp_path / "link"
        link.symlink_to(real)
        self._db_insert(real, [("mine", 210.0, str(link))])
        assert self._discover({"wolt": "testwolt", "dir": real}, 200.0) == "mine"

    def test_skips_ids_another_session_owns(self, tmp_path, monkeypatch):
        home = self._db(tmp_path, monkeypatch, [])
        self._db_insert(home, [("first", 210.0, home), ("second", 215.0, home)])
        data = {"wolt": "testwolt", "dir": home, "created_at": 209}
        assert self._discover(data, 195.0, {"first"}) == "second"

    def test_two_sessions_in_one_dir_each_get_their_own_row(self, tmp_path, monkeypatch):
        home = self._db(tmp_path, monkeypatch, [])
        self._db_insert(home, [("a-row", 101.0, home), ("b-row", 106.0, home)])
        a = {"wolt": "testwolt", "dir": home, "created_at": 100}
        b = {"wolt": "testwolt", "dir": home, "created_at": 105}
        # Whichever poller runs first, neither takes its sibling's row.
        assert self._discover(b, 90.0) == "b-row"
        assert self._discover(a, 85.0, {"b-row"}) == "a-row"
        assert self._discover(a, 85.0) == "a-row"

    def test_no_database_yet(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        assert self._discover({"wolt": "testwolt", "dir": "/w"}, 0.0) is None

    @staticmethod
    def _db_insert(home, rows):
        import sqlite3
        conn = sqlite3.connect(f"{home}/.hermes/state.db")
        conn.executemany(
            "INSERT INTO sessions (id, source, started_at, cwd) VALUES (?, 'cli', ?, ?)",
            [(sid, at, str(cwd)) for sid, at, cwd in rows],
        )
        conn.commit()
        conn.close()

class TestCodexDiscovery:
    """Rollout-id discovery from $CODEX_HOME/sessions."""

    ROLLOUT_UUID = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"

    def _write_rollout(self, wolts_dir, wolt, uuid_, cwd="/somewhere", day="2026/07/14"):
        d = wolts_dir / wolt / ".codex" / "sessions" / day
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"rollout-2026-07-14T12-00-00-{uuid_}.jsonl"
        f.write_text(json.dumps({
            "type": "session_meta",
            "payload": {"cwd": cwd},
        }) + "\n")
        return f

    def test_finds_new_rollout(self, tmp_path, monkeypatch):
        from harnesses import _codex_discover_session_id
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        self._write_rollout(tmp_path, "testwolt", self.ROLLOUT_UUID)
        data = {"wolt": "testwolt", "dir": ""}
        assert _codex_discover_session_id(data, since=0) == self.ROLLOUT_UUID

    def test_ignores_old_rollouts(self, tmp_path, monkeypatch):
        import time as _time
        from harnesses import _codex_discover_session_id
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        self._write_rollout(tmp_path, "testwolt", self.ROLLOUT_UUID)
        data = {"wolt": "testwolt", "dir": ""}
        assert _codex_discover_session_id(data, since=_time.time() + 60) is None

    def test_prefers_cwd_match(self, tmp_path, monkeypatch):
        from harnesses import _codex_discover_session_id
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        other = "b2c3d4e5-f6a7-8901-bcde-f12345678901"
        self._write_rollout(tmp_path, "testwolt", other, cwd="/other/dir")
        self._write_rollout(tmp_path, "testwolt", self.ROLLOUT_UUID, cwd="/right/dir")
        data = {"wolt": "testwolt", "dir": "/right/dir"}
        assert _codex_discover_session_id(data, since=0) == self.ROLLOUT_UUID

    def test_no_sessions_dir(self, tmp_path, monkeypatch):
        from harnesses import _codex_discover_session_id
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        data = {"wolt": "testwolt", "dir": ""}
        assert _codex_discover_session_id(data, since=0) is None


class TestDeliveryAwareInvocation:
    """The spelling of a platform skill in a prompt follows how that wolt's
    skills were DELIVERED. Emitting the plugin spelling at a copy-path wolt
    names a skill it does not have."""

    @pytest.fixture(autouse=True)
    def _wolt(self, tmp_path, monkeypatch, fake_runtime):
        import sessions
        import sites
        import paths

        monkeypatch.setattr(sessions, "WOLTS_DIR", tmp_path)
        monkeypatch.setattr(sessions, "RUN_SESSION_SCRIPT", Path("/bin/true"))
        monkeypatch.setattr(sites, "WOLTS_DIR", tmp_path)
        monkeypatch.setattr(paths, "WOLTS_DIR", tmp_path)
        self.wolts_dir = tmp_path

    def _wolt_json(self, harness, **extra):
        wolt_dir = self.wolts_dir / "testwolt" / "wolt"
        wolt_dir.mkdir(parents=True, exist_ok=True)
        (wolt_dir / "site").mkdir(exist_ok=True)
        (wolt_dir / "site" / "index.html").write_text("<h1>t</h1>")
        (wolt_dir / "wolt.json").write_text(json.dumps(
            {"name": "testwolt", "type": "raccoon", "harness": harness, **extra}))

    def _boot_prompt(self, harness, prompt="hello", **extra):
        from sessions import start_session, prepare_session_command, SessionRegistry
        self._wolt_json(harness, **extra)
        result = start_session(wolt="testwolt", prompt=prompt,
                               routing={"adapter": "lodge"})
        cmd = prepare_session_command(result["name"], "spawn", prompt)
        stamped = SessionRegistry(self.wolts_dir).get(
            result["name"], check_alive=False).get("pending_boot_prompt", "")
        return stamped or cmd

    def test_a_copy_path_claude_wolt_gets_the_legacy_name(self):
        assert "/woltspace-start-chat" in self._boot_prompt("claude")

    def test_a_copy_path_codex_wolt_gets_the_legacy_name(self):
        """Pre-change codex emitted `@woltspace-start-chat`. Nothing about the
        rename changed what a copy-path wolt has on disk."""
        assert "@woltspace-start-chat" in self._boot_prompt("codex")

    def test_spawn_keeps_session_untitled_until_it_describes_itself(self):
        from sessions import start_session, prepare_session_command, SessionRegistry

        self._wolt_json("codex")
        prompt = "Fix the thing on the lodge page!"
        result = start_session(wolt="testwolt", prompt=prompt, routing={"adapter": "lodge"})
        prepare_session_command(result["name"], "spawn", prompt)

        stored = SessionRegistry(self.wolts_dir).get(result["name"], check_alive=False)
        assert stored["title"] == ""
        assert stored["prompt_preview"] == prompt

    def test_a_plugin_claude_wolt_gets_the_namespaced_name(self):
        out = self._boot_prompt("claude", skills_delivery="plugin")
        assert "/woltspace:start-chat" in out
        assert "/woltspace-start-chat" not in out

    def test_a_plugin_codex_wolt_gets_the_namespaced_name(self):
        out = self._boot_prompt("codex", skills_delivery="plugin")
        assert "@woltspace:start-chat" in out
        assert "@woltspace-start-chat" not in out

    def test_an_unreadable_wolt_json_falls_back_to_the_legacy_name(self):
        """Guessing "plugin" wrongly hands a session a name that isn't there;
        guessing "copy" wrongly is where the whole colony already lives."""
        from sessions import start_session, prepare_session_command, SessionRegistry
        self._wolt_json("claude")
        result = start_session(wolt="testwolt", prompt="hello",
                               routing={"adapter": "lodge"})
        (self.wolts_dir / "testwolt" / "wolt" / "wolt.json").write_text("{broken")
        prepare_session_command(result["name"], "spawn", "hello")
        # claude takes the prompt on the CLI, so read it back off the command
        cmd = prepare_session_command(result["name"], "spawn", "hello")
        assert "/woltspace-start-chat" in cmd


class TestPlatformInvocationDetection:
    """start-chat is skipped when a prompt already opens a skill — and only
    then. A prompt that merely mentions one is prose."""

    def _skips_start_chat(self, prompt, harness="claude", delivery="copy"):
        from sessions import _invokes_platform_skill
        return _invokes_platform_skill(prompt, harness, delivery)

    def test_a_real_invocation_is_recognised_in_either_spelling(self):
        assert self._skips_start_chat("/woltspace-create-wolt")
        assert self._skips_start_chat("/woltspace:create-wolt")
        assert self._skips_start_chat("@woltspace-create-wolt", harness="codex")
        assert self._skips_start_chat("please run /woltspace:notify now")

    def test_merely_talking_about_a_skill_is_not_an_invocation(self):
        """A substring match here silently costs the session its boot context."""
        assert not self._skips_start_chat("rename woltspace-notify to notify")
        assert not self._skips_start_chat("the woltspace: namespace is new")
        assert not self._skips_start_chat("grep for woltspace-* in the repo")

    def test_a_bare_sigil_only_counts_where_names_are_bare(self):
        # opencode + plugin delivery is the one shape with bare names
        assert self._skips_start_chat("/create-wolt", harness="opencode",
                                      delivery="plugin")
        assert self._skips_start_chat(" /create-wolt", harness="opencode",
                                      delivery="plugin")
        # everywhere else a bare "/foo" is a wolt-owned skill, not ours to read
        assert not self._skips_start_chat("/create-wolt", harness="claude",
                                          delivery="plugin")
        assert not self._skips_start_chat("/create-wolt", harness="opencode",
                                          delivery="copy")


class TestTableShape:
    """Every harness entry must carry the keys the platform relies on."""

    REQUIRED_KEYS = {"wrapper", "command", "process_names", "models",
                     "model_catalog", "skill_invoke", "platform_skill_invoke",
                     "instructions_file",
                     "auth_file", "preset_session_id", "discover_session_id",
                     "paste_settle", "label", "emoji"}

    def test_all_entries_complete(self):
        for name, entry in HARNESSES.items():
            missing = self.REQUIRED_KEYS - set(entry)
            assert not missing, f"harness '{name}' missing keys: {missing}"

    def test_every_harness_pauses_before_enter(self):
        """Claude and codex have each lost an Enter that came right after a
        paste, so no engine sends its Enter without a pause."""
        for name, entry in HARNESSES.items():
            assert entry["paste_settle"] >= 0.5, (
                f"harness '{name}' paste_settle {entry['paste_settle']} < 0.5")

    def test_plugin_delivery_is_spelled_per_harness(self):
        """claude and codex namespace platform skills under `woltspace:` — one
        via the plugin, one via the .claude-plugin-rooted tree. opencode
        (benched live, 1.18.29 and 2.4.5) namespaces nothing: bare frontmatter names,
        with the leading space that keeps "/" out of the command palette."""
        from harnesses import platform_skill_invoke
        for harness, expected in (("claude", "/woltspace:start-chat"),
                                  ("codex", "@woltspace:start-chat"),
                                  ("opencode", " /start-chat")):
            assert platform_skill_invoke(
                harness, "start-chat", delivery="plugin") == expected

    def test_copy_delivery_keeps_the_prefixed_name_every_wolt_already_has(self):
        """The un-ratcheted colony's skills are literally named
        `woltspace-start-chat`. Spelling them the plugin way names a skill that
        is not there."""
        from harnesses import platform_skill_invoke
        for harness, expected in (("claude", "/woltspace-start-chat"),
                                  ("codex", "@woltspace-start-chat"),
                                  ("opencode", "/woltspace-start-chat")):
            assert platform_skill_invoke(
                harness, "start-chat", delivery="copy") == expected

    def test_copy_delivery_is_the_default(self):
        """A caller with no wolt in hand must not guess "plugin"."""
        from harnesses import platform_skill_invoke
        assert platform_skill_invoke("claude", "start-chat") == "/woltspace-start-chat"

    def test_a_harness_without_a_platform_template_falls_back(self, monkeypatch):
        from harnesses import HARNESSES as table, platform_skill_invoke
        monkeypatch.delitem(table["claude"], "platform_skill_invoke")
        assert platform_skill_invoke(
            "claude", "viewport", delivery="plugin") == "/viewport"

    def test_default_exists(self):
        assert DEFAULT_HARNESS in HARNESSES


class TestHarnessMetadata:
    """The JSON-safe view the pickers consume."""

    def test_metadata_shape(self):
        from harnesses import harness_metadata
        meta = harness_metadata()
        ids = {m["id"] for m in meta}
        assert {"claude", "codex", "opencode", "pi", "hermes"} <= ids
        experimental = {m["id"] for m in meta if m["experimental"]}
        assert experimental == {"opencode", "pi", "hermes", "antigravity"}
        for m in meta:
            assert m["label"] and m["emoji"]
            assert set(m["models"]) == {"raccoon", "beaver", "otter"}
            # every entry carries a selectable model catalog of {id,label}
            assert m["catalog"] and all(c["id"] and c["label"] for c in m["catalog"])

    def test_every_harness_has_its_svg_icon(self):
        from harnesses import harness_metadata
        static = Path(__file__).resolve().parent.parent / "public" / "static"
        for m in harness_metadata():
            assert m["icon"] == f"/static/engines/{m['id']}.svg"
            svg = (static / m["icon"].removeprefix("/static/")).read_text()
            assert svg.startswith("<svg ") and 'viewBox="0 0 24 24"' in svg

    def test_metadata_is_json_safe(self):
        import json
        from harnesses import harness_metadata
        json.dumps(harness_metadata())  # must not raise (no functions/sets)


class TestDefaultHarness:
    """Lodge default read/write against woltspace.json."""

    def test_missing_config_falls_back(self, tmp_path, monkeypatch):
        from harnesses import get_default_harness
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        assert get_default_harness() == "claude"

    def test_set_and_get_roundtrip(self, tmp_path, monkeypatch):
        import json
        from harnesses import get_default_harness, set_default_harness
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        (tmp_path / "woltspace.json").write_text(json.dumps({"telegram": {"x": 1}}))
        set_default_harness("codex")
        assert get_default_harness() == "codex"
        # preserves other keys
        cfg = json.loads((tmp_path / "woltspace.json").read_text())
        assert cfg["telegram"] == {"x": 1}
        assert cfg["harness"]["default"] == "codex"

    def test_set_rejects_unknown(self, tmp_path, monkeypatch):
        import pytest as _pytest
        from harnesses import set_default_harness
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        with _pytest.raises(ValueError):
            set_default_harness("winamp")

    def test_malformed_config_falls_back(self, tmp_path, monkeypatch):
        from harnesses import get_default_harness
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        (tmp_path / "woltspace.json").write_text("{ not json")
        assert get_default_harness() == "claude"


class TestSessionHarnessPlumbing:
    """harness flows: param > wolt.json default > platform default; stored for life."""

    @pytest.fixture(autouse=True)
    def setup_wolt(self, tmp_path, monkeypatch):
        import sessions
        import sites
        import paths

        monkeypatch.setattr(sessions, "WOLTS_DIR", tmp_path)
        monkeypatch.setattr(sessions, "RUN_SESSION_SCRIPT", Path("/bin/true"))
        monkeypatch.setattr(sites, "WOLTS_DIR", tmp_path)
        monkeypatch.setattr(paths, "WOLTS_DIR", tmp_path)

        wolt_dir = tmp_path / "testwolt" / "wolt"
        wolt_dir.mkdir(parents=True)
        site_dir = wolt_dir / "site"
        site_dir.mkdir()
        (site_dir / "index.html").write_text("<h1>test</h1>")
        (wolt_dir / "wolt.json").write_text(json.dumps({
            "name": "testwolt", "type": "raccoon",
        }))
        self.wolts_dir = tmp_path
        self.wolt_json = wolt_dir / "wolt.json"

    def _start(self, **kwargs):
        from sessions import start_session
        return start_session(wolt="testwolt", prompt="hello", **kwargs)

    def _session_data(self, name):
        from sessions import SessionRegistry
        return SessionRegistry(self.wolts_dir).get(name, check_alive=False)

    def test_default_harness_is_claude(self):
        result = self._start()
        assert result["harness"] == "claude"
        assert self._session_data(result["name"])["harness"] == "claude"

    def test_wolt_json_default_applies(self):
        self.wolt_json.write_text(json.dumps({
            "name": "testwolt", "type": "raccoon", "harness": "claude",
        }))
        result = self._start()
        assert result["harness"] == "claude"

    def test_unknown_harness_in_wolt_json_falls_back_while_explicit_override_is_refused(self):
        from sessions import InvalidEngine
        self.wolt_json.write_text(json.dumps({
            "name": "testwolt", "type": "raccoon", "harness": "winamp",
        }))
        result = self._start()
        assert result["harness"] == "claude"
        with pytest.raises(InvalidEngine, match="unknown harness"):
            self._start(harness="winamp")

    def test_lodge_default_applies_when_no_override(self, monkeypatch):
        """A wolt with no harness field follows the woltspace.json lodge default."""
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(self.wolts_dir))
        (self.wolts_dir / "woltspace.json").write_text(json.dumps({"harness": {"default": "codex"}}))
        # wolt.json has no harness override
        result = self._start()
        assert result["harness"] == "codex"
        assert self._session_data(result["name"])["harness"] == "codex"

    def test_wolt_override_beats_lodge_default(self, monkeypatch):
        """A pinned wolt.json harness wins over the lodge default."""
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(self.wolts_dir))
        (self.wolts_dir / "woltspace.json").write_text(json.dumps({"harness": {"default": "codex"}}))
        self.wolt_json.write_text(json.dumps({"name": "testwolt", "type": "raccoon", "harness": "claude"}))
        result = self._start()
        assert result["harness"] == "claude"

    def test_codex_spawn_has_no_preset_id(self):
        """codex assigns its own session id — spawn must not stamp one."""
        from sessions import prepare_session_command
        result = self._start(harness="codex")
        assert result["harness"] == "codex"
        cmd = prepare_session_command(result["name"], "spawn", "hello world")
        assert "wcodex" in cmd
        assert "--session-id" not in cmd
        assert not self._session_data(result["name"]).get("harness_session_id")

    def test_codex_discover_stamps_id(self, monkeypatch):
        """discover_session_id_for finds the rollout and stamps the registry."""
        import json as _json
        from datetime import datetime, timezone
        from sessions import discover_session_id_for
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(self.wolts_dir))
        result = self._start(harness="codex")
        rollout_uuid = "c3d4e5f6-a7b8-9012-cdef-123456789012"
        d = self.wolts_dir / "testwolt" / ".codex" / "sessions" / "2026" / "07" / "14"
        d.mkdir(parents=True)
        session_dir = self._session_data(result["name"])["dir"]
        (d / f"rollout-2026-07-14T12-00-00-{rollout_uuid}.jsonl").write_text(
            _json.dumps({"payload": {
                "cwd": session_dir,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }}) + "\n"
        )
        assert discover_session_id_for(result["name"], timeout=5) == rollout_uuid
        assert self._session_data(result["name"])["harness_session_id"] == rollout_uuid

    def test_claude_discover_returns_preset_id(self):
        """For preset-id harnesses discover-id is an immediate no-op."""
        from sessions import discover_session_id_for, prepare_session_command
        result = self._start()
        prepare_session_command(result["name"], "spawn", "hello")
        stamped = self._session_data(result["name"])["harness_session_id"]
        assert discover_session_id_for(result["name"], timeout=5) == stamped

    def test_old_sessions_without_harness_resolve_to_claude(self, agent_comes_up):
        """Sessions created before the harness field must resume on claude."""
        from sessions import SessionRegistry
        reg = SessionRegistry(self.wolts_dir)
        data = reg.create("testwolt-old-dam-abc123", wolt="testwolt")
        # Simulate a pre-harness session file
        del data["harness"]
        reg._write("testwolt", "testwolt-old-dam-abc123", data)
        reg.update("testwolt-old-dam-abc123", wolt="testwolt",
                   claude_session_id="a1b2c3d4-e5f6-7890-abcd-ef1234567890")

        from sessions import prepare_session_command, resume_session
        with patch("sessions.subprocess.run") as mock_run, \
             patch("sessions._tmux_alive", return_value=False):
            result = resume_session("testwolt-old-dam-abc123", "hello")
        assert result["status"] == "respawned"
        cmd_str = str([c for c in mock_run.call_args_list if "new-session" in str(c)][0])
        assert "--resume" in cmd_str  # wrapper delivered in resume mode
        # The agent-level command falls back to the legacy claude_session_id
        cmd = prepare_session_command("testwolt-old-dam-abc123", "resume", "hello")
        assert "wclaude" in cmd
        assert "--resume a1b2c3d4-e5f6-7890-abcd-ef1234567890" in cmd


class TestBootPromptViaPaste:
    """opencode boot prompts: stamped by prepare, pasted by deliver_boot_prompt.

    The opencode TUI dispatches a CLI --prompt before model resolution
    finishes (first message lands on the fallback provider) and a leading
    "/" opens its command palette without submitting — so the prompt is
    stamped as pending_boot_prompt and pasted in after the TUI paints.
    """

    @pytest.fixture(autouse=True)
    def setup_wolt(self, tmp_path, monkeypatch, fake_runtime):
        import sessions
        import sites
        import paths

        monkeypatch.setattr(sessions, "WOLTS_DIR", tmp_path)
        monkeypatch.setattr(sessions, "RUN_SESSION_SCRIPT", Path("/bin/true"))
        monkeypatch.setattr(sites, "WOLTS_DIR", tmp_path)
        monkeypatch.setattr(paths, "WOLTS_DIR", tmp_path)

        wolt_dir = tmp_path / "testwolt" / "wolt"
        wolt_dir.mkdir(parents=True)
        (wolt_dir / "site").mkdir()
        (wolt_dir / "site" / "index.html").write_text("<h1>test</h1>")
        (wolt_dir / "wolt.json").write_text(json.dumps({
            "name": "testwolt", "type": "raccoon", "harness": "opencode",
        }))
        self.wolts_dir = tmp_path
        self.runtime = fake_runtime

    def _start(self, **kwargs):
        from sessions import start_session
        return start_session(wolt="testwolt", prompt="hello", **kwargs)

    def _session_data(self, name):
        from sessions import SessionRegistry
        return SessionRegistry(self.wolts_dir).get(name, check_alive=False)

    def _stamp_resume_id(self, name):
        """Give the session the conversation id a real one would carry.

        opencode assigns its own session id, so run-session.sh discovers and
        stamps it just after launch (discover_session_id). Nothing can be
        resumed before that lands — prepare_session_command now refuses rather
        than building a resume command with an empty id — so a resume test has
        to stand where a launched session stands.
        """
        from sessions import SessionRegistry
        SessionRegistry(self.wolts_dir).update(
            name, wolt="testwolt", harness_session_id="ses_2f0a1c9d4e",
        )

    def test_spawn_stamps_pending_and_omits_prompt(self):
        from sessions import prepare_session_command
        result = self._start()
        cmd = prepare_session_command(result["name"], "spawn", "/woltspace:create-wolt")
        assert "wopencode" in cmd
        assert "--prompt" not in cmd
        # The full assembled prompt (skill invocation intact) is stamped
        assert self._session_data(result["name"])["pending_boot_prompt"] == "/woltspace:create-wolt"

    def test_a_bare_name_invocation_still_suppresses_start_chat(self):
        """Under plugin delivery opencode names platform skills bare, so there
        is no `woltspace:` to look for — a prompt that opens with the sigil is
        the invocation."""
        from sessions import prepare_session_command
        wolt_json = self.wolts_dir / "testwolt" / "wolt" / "wolt.json"
        wolt_json.write_text(json.dumps({
            "name": "testwolt", "type": "raccoon", "harness": "opencode",
            "skills_delivery": "plugin",
        }))
        result = self._start()
        prepare_session_command(result["name"], "spawn", " /create-wolt")
        stamped = self._session_data(result["name"])["pending_boot_prompt"]
        assert stamped == " /create-wolt"
        assert "start-chat" not in stamped

    def test_a_plugin_wolt_gets_the_bare_start_chat(self):
        from sessions import prepare_session_command
        wolt_json = self.wolts_dir / "testwolt" / "wolt" / "wolt.json"
        wolt_json.write_text(json.dumps({
            "name": "testwolt", "type": "raccoon", "harness": "opencode",
            "skills_delivery": "plugin",
        }))
        result = self._start()
        prepare_session_command(result["name"], "spawn", "hello world")
        assert self._session_data(result["name"])["pending_boot_prompt"] == \
            "hello world /start-chat lodge testwolt"

    def test_resume_stamps_pending_and_omits_prompt(self):
        from sessions import prepare_session_command
        result = self._start()
        self._stamp_resume_id(result["name"])
        cmd = prepare_session_command(result["name"], "resume", "continue please")
        assert "--prompt" not in cmd
        assert self._session_data(result["name"])["pending_boot_prompt"] == "continue please"

    def test_resume_without_prompt_stamps_nothing(self):
        from sessions import prepare_session_command
        result = self._start()
        self._stamp_resume_id(result["name"])
        prepare_session_command(result["name"], "resume", "")
        assert not self._session_data(result["name"]).get("pending_boot_prompt")

    def test_claude_spawn_keeps_cli_prompt(self, monkeypatch):
        """Only prompt_via_paste harnesses divert — claude is untouched."""
        from sessions import prepare_session_command
        (self.wolts_dir / "testwolt" / "wolt" / "wolt.json").write_text(json.dumps({
            "name": "testwolt", "type": "raccoon", "harness": "claude",
        }))
        result = self._start()
        cmd = prepare_session_command(result["name"], "spawn", "/woltspace:create-wolt")
        assert "/woltspace:create-wolt" in cmd
        assert not self._session_data(result["name"]).get("pending_boot_prompt")

    def test_deliver_pastes_once_tui_ready_and_clears_stamp(self, monkeypatch):
        import sessions
        from sessions import deliver_boot_prompt, prepare_session_command
        result = self._start()
        name = result["name"]
        prepare_session_command(name, "spawn", "/woltspace:create-wolt")

        pasted = []
        monkeypatch.setattr(sessions, "_tmux_paste",
                            lambda target, text, settle=0.0: pasted.append((target, text, settle)))

        # First capture: marker absent (blank pane) → satisfies absent-first.
        # Second: marker present → ready.
        self.runtime.feed_capture(["", "┃ Ask anything...\n tab agents  ctrl+p commands"])
        monkeypatch.setattr(sessions.time, "sleep", lambda s: None)

        assert deliver_boot_prompt(name, timeout=5) is True
        # Leading slash gets a space guard (opencode palette defuse)
        assert pasted == [(name, " /woltspace:create-wolt", 0.5)]
        # The readiness gate waits for the marker to CLEAR on repaint, so it
        # must read the VISIBLE pane — no -S. With scrollback, a marker that
        # scrolled off screen still reads as present, seen_absent never flips,
        # and the prompt is stranded until the timeout.
        assert [start for _, start in self.runtime.captures] == [None, None]
        assert self._session_data(name)["pending_boot_prompt"] == ""
        # Second call is a no-op — the stamp is gone
        assert deliver_boot_prompt(name, timeout=5) is False

    def test_deliver_ignores_stale_marker_until_pane_repaints(self, monkeypatch):
        """Revive path: the dead TUI's frozen frame still shows the marker.
        deliver must wait for it to clear (repaint) before accepting it."""
        import sessions
        from sessions import deliver_boot_prompt, prepare_session_command
        result = self._start()
        name = result["name"]
        prepare_session_command(name, "spawn", "hello world")

        pasted = []
        monkeypatch.setattr(sessions, "_tmux_paste",
                            lambda target, text, settle=0.0: pasted.append(text))
        # Marker present on the FIRST capture (stale frame). If deliver
        # accepted it, it would paste into the frozen pane. It must wait for a
        # capture without the marker (repaint) then one with it again.
        self.runtime.feed_capture([
            "old frame\n ctrl+p commands",   # stale — must be rejected
            "booting...",                     # repaint, marker gone
            "fresh TUI\n ctrl+p commands",   # real ready
        ])
        monkeypatch.setattr(sessions.time, "sleep", lambda s: None)

        assert deliver_boot_prompt(name, timeout=5) is True
        assert pasted == ["hello world /woltspace-start-chat lodge testwolt"]
        # Three visible-pane reads: stale frame, repaint, real marker.
        assert [start for _, start in self.runtime.captures] == [None, None, None]

    def test_deliver_accepts_any_of_several_markers(self, monkeypatch):
        """hermes has two front ends with different screens: classic chat
        ("Type your message") and --tui (status bar " ready │ "). Either one,
        after an absent frame, means the boot prompt can be pasted."""
        import sessions
        from harnesses import HARNESSES
        from sessions import deliver_boot_prompt, prepare_session_command
        assert set(HARNESSES["hermes"]["tui_ready_marker"]) == {"Type your message", " ready │ "}
        result = self._start()
        name = result["name"]
        prepare_session_command(name, "spawn", "hello world")

        monkeypatch.setitem(HARNESSES["opencode"], "tui_ready_marker", HARNESSES["hermes"]["tui_ready_marker"])
        pasted = []
        monkeypatch.setattr(sessions, "_tmux_paste",
                            lambda target, text, settle=0.0: pasted.append(text))
        self.runtime.feed_capture([" ─ starting │ qwen", " ─ ready │ qwen │ 1s\n ❯ Try something"])
        monkeypatch.setattr(sessions.time, "sleep", lambda s: None)

        assert deliver_boot_prompt(name, timeout=5) is True
        assert pasted == ["hello world /woltspace-start-chat lodge testwolt"]

    def test_deliver_without_marker_falls_back_to_settle(self, monkeypatch):
        """A prompt_via_paste harness with no tui_ready_marker must still
        deliver (via the fixed settle) rather than loop until timeout."""
        import sessions
        from harnesses import HARNESSES
        from sessions import deliver_boot_prompt, prepare_session_command
        result = self._start()
        name = result["name"]
        prepare_session_command(name, "spawn", "hello world")

        monkeypatch.setitem(HARNESSES["opencode"], "tui_ready_marker", "")
        pasted = []
        monkeypatch.setattr(sessions, "_tmux_paste",
                            lambda target, text, settle=0.0: pasted.append(text))
        # Pane never shows any marker — with the old code this would strand.
        monkeypatch.setattr(sessions.subprocess, "run",
                            lambda *a, **k: type("R", (), {"stdout": "no marker here"})())
        monkeypatch.setattr(sessions.time, "sleep", lambda s: None)

        assert deliver_boot_prompt(name, timeout=5) is True
        assert pasted == ["hello world /woltspace-start-chat lodge testwolt"]

    def test_concurrent_deliver_does_not_double_paste(self, monkeypatch):
        """A second poller that runs after the stamp is claimed must bail."""
        import sessions
        from sessions import deliver_boot_prompt, prepare_session_command
        result = self._start()
        name = result["name"]
        prepare_session_command(name, "spawn", "hello world")

        pasted = []
        monkeypatch.setattr(sessions, "_tmux_paste",
                            lambda target, text, settle=0.0: pasted.append(text))
        self.runtime.feed_capture(["", "ctrl+p commands"])
        monkeypatch.setattr(sessions.time, "sleep", lambda s: None)

        assert deliver_boot_prompt(name, timeout=5) is True
        # A second poller (marker present from the start) finds the stamp gone
        self.runtime.feed_capture("ctrl+p commands")
        assert deliver_boot_prompt(name, timeout=5) is False
        assert pasted == ["hello world /woltspace-start-chat lodge testwolt"]  # only once

    def test_resume_with_prompt_merges_preserved_stamp(self):
        """A boot prompt stranded by a boot-time crash must not be clobbered
        when the bot resumes the session with the user's next message."""
        from sessions import prepare_session_command, SessionRegistry
        result = self._start()
        name = result["name"]
        # Simulate a boot prompt that deliver_boot_prompt never got to send
        prepare_session_command(name, "spawn", "/woltspace:create-wolt")
        assert self._session_data(name)["pending_boot_prompt"] == "/woltspace:create-wolt"
        # Bot resumes with the user's message
        self._stamp_resume_id(name)
        prepare_session_command(name, "resume", "hey are you there")
        assert self._session_data(name)["pending_boot_prompt"] == \
            "/woltspace:create-wolt hey are you there"

    def test_deliver_no_space_guard_for_non_slash_prompt(self, monkeypatch):
        """A normal prompt is pasted verbatim — the guard only touches "/"."""
        import sessions
        from sessions import deliver_boot_prompt, prepare_session_command
        result = self._start()
        name = result["name"]
        self._stamp_resume_id(name)
        prepare_session_command(name, "resume", "just chatting")

        pasted = []
        monkeypatch.setattr(sessions, "_tmux_paste",
                            lambda target, text, settle=0.0: pasted.append(text))
        self.runtime.feed_capture(["", "ctrl+p commands"])
        monkeypatch.setattr(sessions.time, "sleep", lambda s: None)

        assert deliver_boot_prompt(name, timeout=5) is True
        assert pasted == ["just chatting"]
        assert all(start is None for _, start in self.runtime.captures)

    def test_deliver_leaves_stamp_when_tui_never_paints(self, monkeypatch):
        """Agent died at boot → keep the stamp so a --resume respawn delivers it."""
        import sessions
        from sessions import deliver_boot_prompt, prepare_session_command
        result = self._start()
        name = result["name"]
        prepare_session_command(name, "spawn", "hello")

        # Marker never appears (agent died at boot) — exercise the real poll
        # loop with a short timeout, not the pre-expired-deadline shortcut.
        self.runtime.feed_capture("booting, no tui yet")
        monkeypatch.setattr(sessions.time, "sleep", lambda s: None)
        monkeypatch.setattr(sessions, "_tmux_paste",
                            lambda *a, **k: pytest.fail("must not paste before TUI paints"))

        assert deliver_boot_prompt(name, timeout=2) is False
        # Stamp survives (full assembled prompt — start-chat appended)
        assert self._session_data(name)["pending_boot_prompt"] == "hello /woltspace-start-chat lodge testwolt"

    def test_deliver_noop_for_claude_sessions(self):
        from sessions import deliver_boot_prompt, prepare_session_command
        (self.wolts_dir / "testwolt" / "wolt" / "wolt.json").write_text(json.dumps({
            "name": "testwolt", "type": "raccoon", "harness": "claude",
        }))
        result = self._start()
        prepare_session_command(result["name"], "spawn", "hello")
        assert deliver_boot_prompt(result["name"], timeout=1) is False


class TestModelCatalog:
    """Selectable model list: built-in seed, overridable via woltspace.json."""

    def test_seed_includes_new_models(self):
        claude_ids = {m["id"] for m in model_catalog("claude")}
        assert {"opus", "sonnet", "haiku", "fable"} <= claude_ids
        codex_ids = {m["id"] for m in model_catalog("codex")}
        assert {"gpt-5.5", "gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.6-sol"} <= codex_ids

    def test_entries_have_id_and_label(self):
        for c in model_catalog("claude"):
            assert c["id"] and c["label"]

    def test_unknown_harness_uses_default_catalog(self):
        # resolve_harness folds unknown -> claude
        assert model_catalog("winamp") == model_catalog("claude")

    def test_overlay_replaces_catalog_string_ids(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        (tmp_path / "woltspace.json").write_text(json.dumps(
            {"harness": {"models": {"claude": {"catalog": ["opus", "fable"]}}}}))
        ids = [m["id"] for m in model_catalog("claude")]
        assert ids == ["opus", "fable"]  # haiku/sonnet dropped by overlay
        # label still resolved from the seed
        labels = {m["id"]: m["label"] for m in model_catalog("claude")}
        assert labels["opus"] == "Opus"

    def test_overlay_can_add_new_model_by_id(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        (tmp_path / "woltspace.json").write_text(json.dumps(
            {"harness": {"models": {"claude": {"catalog": ["opus", "brand-new"]}}}}))
        cat = {m["id"]: m["label"] for m in model_catalog("claude")}
        assert cat["brand-new"] == "brand-new"  # label falls back to id

    def test_overlay_object_entries(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        (tmp_path / "woltspace.json").write_text(json.dumps(
            {"harness": {"models": {"claude": {"catalog": [{"id": "x", "label": "Fancy X"}]}}}}))
        assert model_catalog("claude") == [{"id": "x", "label": "Fancy X"}]

    def test_malformed_config_yields_seed(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        (tmp_path / "woltspace.json").write_text("{ not json")
        assert {m["id"] for m in model_catalog("claude")} >= {"opus", "fable"}

    def test_claude_alias_labels_do_not_claim_versions(self):
        assert {m["id"]: m["label"] for m in model_catalog("claude")} == {
            "opus": "Opus", "sonnet": "Sonnet", "haiku": "Haiku", "fable": "Fable",
        }


class TestModelDiscovery:
    def test_real_shape_filters_hidden_and_keeps_order(self):
        raw = (Path(__file__).parent / "fixtures" / "codex-models.json").read_text()
        assert harnesses._parse_codex_models(raw) == [
            {"id": "gpt-6-astra", "label": "GPT-6 Astra"},
            {"id": "gpt-6-sol", "label": "GPT-6 Sol"},
        ]

    @pytest.mark.parametrize("raw", [
        "not json", "[]", "{}", '{"models":{}}',
        '{"models":[{"visibility":"list","slug":"x"}]}',
    ])
    def test_unexpected_shapes_return_empty(self, raw):
        assert harnesses._parse_codex_models(raw) == []

    @pytest.mark.parametrize("effect", [
        FileNotFoundError(),
        __import__("subprocess").TimeoutExpired("codex", 5),
    ])
    def test_process_failures_return_empty(self, monkeypatch, effect):
        monkeypatch.setattr(
            harnesses.subprocess, "run",
            lambda *a, **k: (_ for _ in ()).throw(effect),
        )
        assert harnesses._discover_codex_models() == []

    def test_nonzero_and_bad_json_return_empty(self, monkeypatch):
        result = __import__("subprocess").CompletedProcess(
            [], 1, stdout="{}", stderr="bad")
        monkeypatch.setattr(harnesses.subprocess, "run", lambda *a, **k: result)
        assert harnesses._discover_codex_models() == []
        result.returncode, result.stdout = 0, "bad json"
        assert harnesses._discover_codex_models() == []

    def test_discovery_invocation_is_bounded_and_noninteractive(self, monkeypatch):
        seen = {}

        def fake_run(*args, **kwargs):
            seen.update({"args": args, **kwargs})
            return __import__("subprocess").CompletedProcess(
                args, 0, stdout='{"models":[]}')

        monkeypatch.setattr(harnesses.subprocess, "run", fake_run)
        assert harnesses._discover_codex_models() == []
        assert seen["args"][0] == ["codex", "debug", "models"]
        assert seen["stdin"] is harnesses.subprocess.DEVNULL
        assert seen["timeout"] == 5

    def test_cache_roundtrip_and_staleness(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        models = [{"id": "gpt-6-astra", "label": "GPT-6 Astra"}]
        harnesses._write_model_cache("codex", models, fetched_at=1000)
        assert harnesses._read_model_cache("codex") == (models, 1000.0)
        assert not harnesses._model_cache_stale("codex", now=1001)
        assert harnesses._model_cache_stale(
            "codex", now=1000 + harnesses.MODEL_CACHE_MAX_AGE)
        cache = tmp_path / ".space" / "models" / "codex.json"
        assert cache.stat().st_mode & 0o777 == 0o600

    def test_discovered_catalog_precedes_seed_and_keeps_seed_pins(
        self, tmp_path, monkeypatch,
    ):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        harnesses._write_model_cache("codex", [
            {"id": "gpt-6-astra", "label": "GPT-6 Astra"},
            {"id": "gpt-5.6-sol", "label": "Fresh Sol"},
        ])
        catalog = model_catalog("codex")
        assert catalog[:2] == [
            {"id": "gpt-6-astra", "label": "GPT-6 Astra"},
            {"id": "gpt-5.6-sol", "label": "Fresh Sol"},
        ]
        assert sum(m["id"] == "gpt-5.6-sol" for m in catalog) == 1
        assert any(m["id"] == "gpt-5.5" for m in catalog)
        assert is_valid_model("codex", "gpt-6-astra")

    def test_overlay_replaces_and_uses_discovered_labels(
        self, tmp_path, monkeypatch,
    ):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        harnesses._write_model_cache("codex", [
            {"id": "gpt-6-astra", "label": "GPT-6 Astra"},
        ])
        (tmp_path / "woltspace.json").write_text(json.dumps({
            "harness": {"models": {"codex": {"catalog": [
                "gpt-6-astra", {"id": "custom", "label": "Owner Choice"},
            ]}}},
        }))
        assert model_catalog("codex") == [
            {"id": "gpt-6-astra", "label": "GPT-6 Astra"},
            {"id": "custom", "label": "Owner Choice"},
        ]

    def test_refresh_failure_preserves_previous_cache(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        old = [{"id": "old", "label": "Old"}]
        harnesses._write_model_cache("codex", old, fetched_at=1)
        monkeypatch.setitem(harnesses.HARNESSES["codex"], "discover_models", lambda: [])
        harnesses._refresh_model_cache("codex")
        assert harnesses._read_model_cache("codex") == (old, 1.0)

    def test_scheduler_allows_only_one_refresh(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        started = []

        class HeldThread:
            def __init__(self, **kwargs):
                started.append(kwargs)

            def start(self):
                pass

        harnesses._model_refreshing.clear()
        monkeypatch.setattr(harnesses.threading, "Thread", HeldThread)
        harnesses.refresh_model_catalogs(force=True)
        harnesses.refresh_model_catalogs(force=True)
        assert len(started) == 1
        assert harnesses._model_refreshing == {"codex"}
        harnesses._model_refreshing.clear()

    def test_stale_picker_reads_schedule_once_without_waiting(
        self, tmp_path, monkeypatch,
    ):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        harnesses._write_model_cache("codex", [
            {"id": "cached", "label": "Cached"},
        ], fetched_at=1)
        started = []

        class HeldThread:
            def __init__(self, **kwargs):
                started.append(kwargs)

            def start(self):
                pass

        harnesses._model_refreshing.clear()
        monkeypatch.setattr(harnesses.threading, "Thread", HeldThread)
        first = harnesses.harness_metadata()
        second = harnesses.harness_metadata()
        assert len(started) == 1
        assert started[0]["target"] is harnesses._refresh_model_cache
        assert next(h for h in first if h["id"] == "codex")["catalog"][0] == {
            "id": "cached", "label": "Cached",
        }
        assert second == first
        harnesses._model_refreshing.clear()


class TestTierDefaultModel:
    """Per-tier default: seed unless woltspace.json overrides it."""

    def test_seed_defaults(self):
        assert tier_default_model("claude", "raccoon") == "opus"
        assert tier_default_model("claude", "otter") == "haiku"
        assert tier_default_model("codex", "beaver") == "gpt-5.6-terra"

    def test_no_tier_is_none(self):
        assert tier_default_model("claude", "") is None
        assert tier_default_model("claude", None) is None

    def test_overlay_overrides_tier(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        (tmp_path / "woltspace.json").write_text(json.dumps(
            {"harness": {"models": {"claude": {"tiers": {"otter": "fable"}}}}}))
        assert tier_default_model("claude", "otter") == "fable"
        # untouched tiers keep the seed
        assert tier_default_model("claude", "raccoon") == "opus"

    def test_creature_model_routes_through_default(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        (tmp_path / "woltspace.json").write_text(json.dumps(
            {"harness": {"models": {"claude": {"tiers": {"raccoon": "fable"}}}}}))
        assert creature_model("claude", "raccoon") == "fable"


RANKED = [
    {"id": "gpt-6-astra", "label": "GPT-6-Astra"},
    {"id": "gpt-6-sol", "label": "GPT-6-Sol"},
    {"id": "gpt-6-luna", "label": "GPT-6-Luna"},
    {"id": "gpt-5.5", "label": "GPT-5.5"},
]


class TestRankedTierDefaults:
    def test_discovered_order_sets_the_defaults(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        harnesses._write_model_cache("codex", RANKED)
        assert tier_default_model("codex", "raccoon") == "gpt-6-astra"
        assert tier_default_model("codex", "beaver") == "gpt-6-sol"
        assert tier_default_model("codex", "otter") == "gpt-6-luna"
        # internal aliases follow the tier they share a default with
        assert tier_default_model("codex", "rodent") == "gpt-6-astra"
        assert tier_default_model("codex", "wolf") == "gpt-6-sol"

    def test_too_short_a_list_keeps_the_seed(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        harnesses._write_model_cache("codex", RANKED[:2])
        assert tier_default_model("codex", "raccoon") == "gpt-5.5"
        assert tier_default_model("codex", "otter") == "gpt-5.6-luna"

    def test_harness_without_discovery_keeps_the_seed(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        harnesses._write_model_cache("claude", RANKED)
        assert tier_default_model("claude", "raccoon") == "opus"

    def test_saved_choice_beats_the_ranking(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        harnesses._write_model_cache("codex", RANKED)
        (tmp_path / "woltspace.json").write_text(json.dumps(
            {"harness": {"models": {"codex": {"tiers": {"raccoon": "gpt-5.5"}}}}}))
        assert tier_default_model("codex", "raccoon") == "gpt-5.5"
        assert harnesses.automatic_tier_model("codex", "raccoon") == "gpt-6-astra"
        assert tier_default_model("codex", "beaver") == "gpt-6-sol"

    @pytest.mark.parametrize("catalog", [
        ["gpt-5.5"],
        ["gpt-6-astra"],
        ["gpt-6-luna", "gpt-5.5"],
        ["gpt-5.6-terra", "gpt-6-sol", "gpt-6-astra", "gpt-5.5"],
    ])
    def test_defaults_stay_inside_the_lodge_catalog(self, tmp_path, monkeypatch, catalog):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        harnesses._write_model_cache("codex", RANKED)
        (tmp_path / "woltspace.json").write_text(json.dumps(
            {"harness": {"models": {"codex": {"catalog": catalog}}}}))
        offered = [m["id"] for m in model_catalog("codex")]
        assert offered == catalog
        for tier in ("raccoon", "beaver", "otter", "rodent", "wolf"):
            chosen = resolve_model("codex", tier)
            assert chosen in catalog, (tier, chosen)
            assert is_valid_model("codex", chosen)

    @pytest.mark.parametrize("harness", ["codex", "claude"])
    @pytest.mark.parametrize("catalog", [
        [], [{}], [7, None], [""], ["   "], [{"id": ""}], [{"id": 7}], [{"id": ["x"]}],
    ])
    def test_an_empty_lodge_catalog_is_ignored_not_escaped(
        self, tmp_path, monkeypatch, harness, catalog,
    ):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        harnesses._write_model_cache("codex", RANKED)
        (tmp_path / "woltspace.json").write_text(json.dumps(
            {"harness": {"models": {harness: {"catalog": catalog}}}}))
        offered = [m["id"] for m in model_catalog(harness)]
        assert offered, "an empty catalog must not leave the harness with no model"
        for tier in ("raccoon", "beaver", "otter", "rodent", "wolf"):
            chosen = resolve_model(harness, tier)
            assert chosen in offered and is_valid_model(harness, chosen), (tier, chosen)

    def test_unusable_catalog_entries_are_skipped_among_good_ones(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        (tmp_path / "woltspace.json").write_text(json.dumps({"harness": {"models": {"claude": {
            "catalog": ["", "opus", {"id": 7}, {"id": "fable", "label": 3}, None]}}}}))
        assert model_catalog("claude") == [
            {"id": "opus", "label": "Opus"}, {"id": "fable", "label": "Fable"}]

    def test_a_saved_choice_the_catalog_dropped_is_ignored(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        harnesses._write_model_cache("codex", RANKED)
        (tmp_path / "woltspace.json").write_text(json.dumps({"harness": {"models": {"codex": {
            "catalog": ["gpt-6-sol", "gpt-6-luna"], "tiers": {"raccoon": "gpt-5.5"}}}}}))
        assert tier_default_model("codex", "raccoon") in ("gpt-6-sol", "gpt-6-luna")

    def test_metadata_reports_automatic_and_saved(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        monkeypatch.setattr(harnesses, "refresh_model_catalogs", lambda **_: None)
        harnesses._write_model_cache("codex", RANKED)
        harnesses.set_tier_defaults("codex", {"otter": "gpt-5.5"})
        codex = next(h for h in harnesses.harness_metadata() if h["id"] == "codex")
        assert codex["models"]["otter"] == "gpt-5.5"
        assert codex["automatic_models"]["otter"] == "gpt-6-luna"
        assert codex["saved_models"] == {"otter": "gpt-5.5"}


class TestSetTierDefaults:
    def test_saves_and_keeps_other_settings(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        (tmp_path / "woltspace.json").write_text(json.dumps(
            {"harness": {"default": "codex"}, "other": {"kept": True}}))
        result = harnesses.set_tier_defaults("claude", {"raccoon": "fable"})
        assert result["raccoon"] == "fable"
        saved = json.loads((tmp_path / "woltspace.json").read_text())
        assert saved["harness"]["default"] == "codex"
        assert saved["other"] == {"kept": True}
        assert saved["harness"]["models"]["claude"]["tiers"] == {"raccoon": "fable"}

    def test_a_chosen_model_is_kept_even_when_it_is_the_automatic_one(
        self, tmp_path, monkeypatch,
    ):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        harnesses._write_model_cache("codex", RANKED)
        assert harnesses.automatic_tier_model("codex", "raccoon") == "gpt-6-astra"
        harnesses.set_tier_defaults("codex", {"raccoon": "gpt-6-astra"})
        assert harnesses._saved_tier_models("codex") == {"raccoon": "gpt-6-astra"}
        # the ranking moves; the owner's choice does not
        harnesses._write_model_cache("codex", [RANKED[1], RANKED[0], RANKED[2], RANKED[3]])
        assert tier_default_model("codex", "raccoon") == "gpt-6-astra"
        assert tier_default_model("codex", "beaver") == "gpt-6-astra"  # still automatic

    def test_an_empty_value_clears_the_choice(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        harnesses.set_tier_defaults("claude", {"otter": "fable"})
        assert harnesses.set_tier_defaults("claude", {"otter": ""})["otter"] == "haiku"
        saved = json.loads((tmp_path / "woltspace.json").read_text())
        assert saved["harness"]["models"]["claude"]["tiers"] == {}

    @pytest.mark.parametrize("existing", [
        '{"harness": {"default": "codex"}, "channels": INVALID}',
        '["not", "an", "object"]',
        '{"harness": "not-an-object", "other": {"kept": true}}',
        '{"harness": {"models": {"claude": {"tiers": ["bad"]}}}, "other": 1}',
    ])
    def test_an_unusable_settings_file_is_never_replaced(
        self, tmp_path, monkeypatch, existing,
    ):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        path = tmp_path / "woltspace.json"
        path.write_text(existing)
        with pytest.raises(ValueError, match="nothing was saved"):
            harnesses.set_tier_defaults("claude", {"otter": "fable"})
        assert path.read_text() == existing
        assert not path.with_suffix(".tmp").exists()

    @pytest.mark.parametrize("existing", [
        '{"channels": INVALID}', '[]', '{"harness": 7}',
    ])
    def test_default_harness_writer_fails_closed_too(self, tmp_path, monkeypatch, existing):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        path = tmp_path / "woltspace.json"
        path.write_text(existing)
        with pytest.raises(ValueError, match="nothing was saved"):
            harnesses.set_default_harness("codex")
        assert path.read_text() == existing

    def test_a_missing_settings_file_is_created(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        assert harnesses.set_default_harness("codex") == "codex"
        assert json.loads((tmp_path / "woltspace.json").read_text()) == {
            "harness": {"default": "codex"}}

    @pytest.mark.parametrize("harness, tiers", [
        ("nope", {"raccoon": "opus"}),
        ("claude", {}),
        ("claude", ["raccoon"]),
        ("claude", {"wolf": "opus"}),
        ("claude", {"raccoon": "gpt-5.5"}),
        ("claude", {"raccoon": ["opus"]}),
    ])
    def test_rejects_bad_requests(self, tmp_path, monkeypatch, harness, tiers):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        with pytest.raises(ValueError):
            harnesses.set_tier_defaults(harness, tiers)

    def test_one_bad_tier_saves_nothing(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        with pytest.raises(ValueError):
            harnesses.set_tier_defaults(
                "claude", {"raccoon": "fable", "otter": "not-a-model"})
        assert not (tmp_path / "woltspace.json").exists()


class TestIsValidModel:
    def test_seed_membership(self):
        assert is_valid_model("claude", "fable")
        assert is_valid_model("codex", "gpt-5.6-sol")

    def test_cross_harness_is_invalid(self):
        assert not is_valid_model("codex", "opus")
        assert not is_valid_model("claude", "gpt-5.5")

    def test_empty_is_invalid(self):
        assert not is_valid_model("claude", "")
        assert not is_valid_model("claude", None)

    def test_freeform_harness_accepts_any_nonempty(self):
        # opencode is freeform: any provider/model string is valid, catalog is
        # just suggestions.
        assert is_valid_model("opencode", "openrouter/qwen/qwen-2.5-72b-instruct")
        assert is_valid_model("opencode", "anything/goes")
        # ...but empty is still invalid even for freeform harnesses
        assert not is_valid_model("opencode", "")
        assert not is_valid_model("opencode", None)
        assert is_valid_model("pi", "openrouter/anthropic/claude-sonnet-5")
        assert is_valid_model("hermes", "openrouter/nousresearch/hermes-4-405b")
        assert not is_valid_model("hermes", "nous/hermes-4")
        assert not is_valid_model("pi", "")
        assert not is_valid_model("pi", "openai/gpt-5.5")


class TestResolveModel:
    """Spawn-time resolution: pin wins iff valid for the resolved harness."""

    def test_no_pin_uses_tier_default(self):
        assert resolve_model("claude", "raccoon", None) == "opus"
        assert resolve_model("claude", "raccoon", "") == "opus"

    def test_valid_pin_wins(self):
        assert resolve_model("claude", "raccoon", "fable") == "fable"

    def test_pin_invalid_for_harness_falls_back(self):
        # "opus" is meaningless to codex -> codex raccoon default
        assert resolve_model("codex", "raccoon", "opus") == "gpt-5.5"

    def test_unknown_pin_falls_back(self):
        assert resolve_model("claude", "otter", "nonsense") == "haiku"

    def test_pin_can_diverge_from_tier(self):
        # Free binding: a raccoon may run a non-thinker model
        assert resolve_model("claude", "raccoon", "haiku") == "haiku"

    def test_freeform_harness_honors_arbitrary_pin(self):
        # opencode (freeform) honors a user-typed provider/model verbatim
        assert resolve_model("opencode", "raccoon",
                             "openrouter/qwen/qwen-2.5-72b-instruct") == \
            "openrouter/qwen/qwen-2.5-72b-instruct"

    def test_freeform_no_pin_still_uses_tier_default(self):
        assert resolve_model("opencode", "raccoon", None) == "openai/gpt-4o"
        assert resolve_model("pi", "raccoon", None) == \
            "openrouter/anthropic/claude-sonnet-5.5"
        assert resolve_model("hermes", "otter", None) == \
            "openrouter/anthropic/claude-haiku-5.5"

    def test_pi_honors_explicit_openrouter_pin(self):
        model = "openrouter/deepseek/deepseek-v4.1-flash"
        assert resolve_model("pi", "raccoon", model) == model


def test_a_missing_engine_is_named_on_a_native_lodge(monkeypatch):
    import harnesses
    from harnesses import HARNESSES, harness_install_problem

    seen = []
    monkeypatch.setattr(
        harnesses, "_engine_on_path", lambda binary: seen.append(binary) or False)
    assert harness_install_problem("hermes", isolation="host") == (
        "Hermes is not installed (no `hermes` on PATH).")
    # A container carries its engines in the image; this PATH says nothing.
    assert harness_install_problem("hermes", isolation="external") == ""
    assert seen == ["hermes"]
    assert all(entry["binary"] for entry in HARNESSES.values())
    assert HARNESSES["antigravity"]["binary"] == "agy"
    monkeypatch.setattr(harnesses, "_engine_on_path", lambda binary: True)
    assert harness_install_problem("pi", isolation="host") == ""


def test_an_engine_left_out_of_the_image_is_named(monkeypatch, tmp_path):
    import harnesses
    from harnesses import HARNESSES, harness_install_problem

    baked = tmp_path / "engines"
    monkeypatch.setattr(harnesses, "IMAGE_ENGINES_FILE", baked)
    # The image's own file decides: an env file handed to docker run cannot
    # hide an engine that is there. No file (older images) carries everything.
    monkeypatch.setenv("WOLTSPACE_ENGINES", "codex")
    assert not any(harness_install_problem(h, isolation="external") for h in HARNESSES)
    baked.write_text("all\n")
    assert not any(harness_install_problem(h, isolation="external") for h in HARNESSES)
    # ... nor claim one that is not.
    monkeypatch.setenv("WOLTSPACE_ENGINES", "all")
    baked.write_text("claude\n")
    assert {h for h in HARNESSES if not harness_install_problem(h, isolation="external")} == {"claude"}
    baked.write_text("codex\n")
    assert {h for h in HARNESSES if not harness_install_problem(h, isolation="external")} == {"claude", "codex"}
    assert harness_install_problem("pi", isolation="external") == (
        f"{HARNESSES['pi']['label']} is not in this lodge's image. "
        "Rebuild it with WOLTSPACE_ENGINES=all to add it.")


# --- permission levels: one table, enforced or refused ---------------------

def _policy(mode, isolation):
    return {"mode": mode, "isolation": isolation, "policy_version": 2}


@pytest.mark.parametrize("harness, mode, isolation, flags", [  # flags: str, or the refusal
    ("claude", "prompt", "host", "--permission-mode manual"),
    ("claude", "auto", "external", "--permission-mode auto"),
    ("claude", "bypass", "external", "--dangerously-skip-permissions"),
    ("codex", "prompt", "host", "-a on-request -s workspace-write"),
    ("codex", "auto", "host", "--approve-for-me -c sandbox_workspace_write.network_access=true"),
    ("codex", "bypass", "external", "--dangerously-bypass-approvals-and-sandbox"),
    ("opencode", "prompt", "host", ""),  # engine settings decide
    ("opencode", "bypass", "host", "--auto"),
    ("hermes", "prompt", "host", ""),
    ("hermes", "bypass", "host", "--yolo"),
    ("antigravity", "prompt", "host", ""),  # applied via --settings
    ("antigravity", "auto", "host", "--mode auto"),
    ("antigravity", "bypass", "host", "--dangerously-skip-permissions"),
    ("codex", "prompt", "external", LevelNotOffered(
        "codex does not offer Ask on external; it offers Bypass; its sandbox cannot start in this container")),
    ("opencode", "auto", "host", LevelNotOffered("opencode does not offer Auto on host")),
    ("hermes", "auto", "host", LevelNotOffered("hermes does not offer Auto on host")),
    ("pi", "prompt", "host", LevelNotOffered(
        "pi does not offer Ask on host; it offers Bypass; grant this wolt and directory first")),
    # The container offers Antigravity Bypass only.
    ("antigravity", "prompt", "external", LevelNotOffered(
        "antigravity does not offer Ask on external; it offers Bypass")),
    ("antigravity", "auto", "external", LevelNotOffered(
        "antigravity does not offer Auto on external; it offers Bypass")),
    ("antigravity", "bypass", "external", "--dangerously-skip-permissions"),
])
def test_each_level_launches_with_its_engine_flags_or_is_refused_never_replaced(harness, mode, isolation, flags):
    if isinstance(flags, LevelNotOffered):
        with pytest.raises(LevelNotOffered, match=re.escape(str(flags))):
            build_command(harness, "resume", resume_id="r1", execution_policy=_policy(mode, isolation))
        return
    assert " ".join(harnesses.policy_flags(harness, _policy(mode, isolation))) == flags
    command = build_command(harness, "spawn", execution_policy=_policy(mode, isolation))
    assert f" {flags}" in command or not flags


def test_levels_list_what_each_engine_offers_on_this_isolation():
    assert harnesses.levels("host")["opencode"] == {"prompt": "Ask (engine settings)", "bypass": "Bypass"}
    assert harnesses.levels("host")["pi"] == {"bypass": "Bypass"}
    assert harnesses.levels("host")["codex"]["prompt"] == "Ask (sandbox escalations)"
    assert harnesses.levels("external")["codex"] == {"bypass": "Bypass"}
    assert harnesses.levels("host")["antigravity"] == {
        "prompt": "Ask",
        "auto": "Auto (sandbox; Ask if unavailable)",
        "bypass": "Bypass (except deny rules)",
    }
    assert harnesses.levels("external")["antigravity"] == {"bypass": "Bypass (except deny rules)"}


@pytest.mark.parametrize("policy_mode, expected_flag, expected_settings", [
    (
        "prompt",
        None,
        {"agentMode": "", "toolPermission": "request-review"},
    ),
    (
        "auto",
        ("--mode", "auto"),
        {
            "agentMode": "auto",
            "toolPermission": "request-review",
            "enableTerminalSandbox": True,
        },
    ),
    (
        "bypass",
        ("--dangerously-skip-permissions",),
        {
            "agentMode": "accept-edits",
            "toolPermission": "always-proceed",
            "artifactReviewPolicy": "always-proceed",
            "enableTerminalSandbox": False,
        },
    ),
])
def test_antigravity_command_emits_policy_flags_and_scoped_settings_for_spawn_and_resume(
    policy_mode, expected_flag, expected_settings,
):
    import shlex

    policy = _policy(policy_mode, "host")
    spawn_args = shlex.split(build_command(
        "antigravity", "spawn",
        session_name="gravy-test-1234", model="gemini-4-neon-high",
        execution_policy=policy,
    ))
    resume_args = shlex.split(build_command(
        "antigravity", "resume",
        session_name="gravy-test-1234", resume_id="conv-uuid-1234",
        model="gemini-4-neon-high", execution_policy=policy,
    ))

    for is_spawn, args in ((True, spawn_args), (False, resume_args)):
        settings = json.loads(args[args.index("--settings") + 1])
        for key, value in expected_settings.items():
            assert settings[key] == value
        assert args[args.index("--model") + 1] == "gemini-4-neon-high"
        if expected_flag is None:
            assert "--mode" not in args
            assert "--dangerously-skip-permissions" not in args
        elif expected_flag == ("--mode", "auto"):
            assert args[args.index("--mode") + 1] == "auto"
            assert "--dangerously-skip-permissions" not in args
            # Auto must never escalate to always-proceed.
            assert settings["toolPermission"] != "always-proceed"
        else:
            assert "--dangerously-skip-permissions" in args
            assert "--mode" not in args
        if is_spawn:
            assert "statusLine" in settings
            assert "gravy-test-1234" in settings["statusLine"]["command"]
            assert "--conversation" not in args
        else:
            assert "statusLine" not in settings
            assert args[args.index("--conversation") + 1] == "conv-uuid-1234"


def test_antigravity_command_refuses_invalid_and_v1_external_policies():
    import shlex

    # Legacy v1 "auto" on host decodes to bypass (consistent across harnesses).
    v1_args = shlex.split(build_command(
        "antigravity", "spawn",
        execution_policy={"mode": "auto", "isolation": "host", "policy_version": 1},
    ))
    assert "--dangerously-skip-permissions" in v1_args
    v1_settings = json.loads(v1_args[v1_args.index("--settings") + 1])
    assert v1_settings["toolPermission"] == "always-proceed"

    # Missing policy defaults to external isolation: Bypass in the container.
    assert "--dangerously-skip-permissions" in shlex.split(build_command("antigravity", "spawn"))

    for bad_policy in (
        {"mode": "turbo", "isolation": "host", "policy_version": 2},
        {"mode": "auto", "isolation": "cloud", "policy_version": 2},
        {"mode": "auto", "isolation": "host", "policy_version": 99},
    ):
        with pytest.raises(ValueError):
            build_command("antigravity", "spawn", execution_policy=bad_policy)


class TestSpawnModel:
    """A launch names no model where the only candidate is a built-in name the harness has not confirmed."""

    def _lodge(self, tmp_path, monkeypatch, config=None):
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        if config is not None:
            (tmp_path / "woltspace.json").write_text(json.dumps({"harness": {"models": {"codex": config}}}))

    def test_an_unconfirmed_seed_is_not_named(self, tmp_path, monkeypatch):
        self._lodge(tmp_path, monkeypatch)  # codex's own list was never read
        assert resolve_model("codex", "raccoon", "") == "gpt-5.5"  # what the pickers show is unchanged
        assert harnesses.spawn_model("codex", "raccoon", "") is None
        assert harnesses.spawn_model("codex", "otter", "") is None
        assert harnesses.spawn_model("codex", "raccoon", "opus") is None  # a pin of another engine falls away

    def test_a_short_list_without_the_seed_does_not_confirm_it(self, tmp_path, monkeypatch):
        self._lodge(tmp_path, monkeypatch)
        harnesses._write_model_cache("codex", RANKED[:2])
        assert harnesses.spawn_model("codex", "raccoon", "") is None

    def test_a_seed_the_harness_lists_is_named(self, tmp_path, monkeypatch):
        self._lodge(tmp_path, monkeypatch)
        harnesses._write_model_cache("codex", RANKED[3:])  # too short to rank, but it carries gpt-5.5
        assert harnesses.spawn_model("codex", "raccoon", "") == "gpt-5.5"

    def test_a_ranked_list_sets_the_model(self, tmp_path, monkeypatch):
        self._lodge(tmp_path, monkeypatch)
        harnesses._write_model_cache("codex", RANKED)
        assert harnesses.spawn_model("codex", "raccoon", "") == "gpt-6-astra"

    def test_what_somebody_chose_is_kept(self, tmp_path, monkeypatch):
        self._lodge(tmp_path, monkeypatch)
        assert harnesses.spawn_model("codex", "raccoon", "gpt-5.5") == "gpt-5.5"  # a pin
        self._lodge(tmp_path, monkeypatch, {"tiers": {"raccoon": "gpt-5.5"}})
        assert harnesses.spawn_model("codex", "raccoon", "") == "gpt-5.5"  # a saved tier
        self._lodge(tmp_path, monkeypatch, {"catalog": ["gpt-5.5", "gpt-5.6-terra"]})
        assert harnesses.spawn_model("codex", "raccoon", "") == "gpt-5.5"  # the lodge's own catalog

    def test_engines_without_their_own_list_are_untouched(self, tmp_path, monkeypatch):
        self._lodge(tmp_path, monkeypatch)
        assert harnesses.spawn_model("claude", "raccoon", "") == "opus"
        assert harnesses.spawn_model("claude", "raccoon", "fable") == "fable"
