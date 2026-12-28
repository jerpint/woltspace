"""Wolt discovery & creature-wolt creation tests — pure Python, no server required.

Tests the discovery, type system, and creature-wolt creation logic
in container/lib/wolts.py.

Usage: uv run pytest test/test_wolts.py -v
"""

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

# Add container and lib to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "container"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "container" / "lib"))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

class TestListWolts:
    """Unit: scanning wolts directories."""

    def test_finds_wolts(self, tmp_path):
        from wolts import list_wolts
        # Create two wolts
        for name, wtype in [("alpha", "rodent"), ("beta", "wolf")]:
            d = tmp_path / name / "wolt"
            d.mkdir(parents=True)
            (d / "wolt.json").write_text(json.dumps({"name": name, "type": wtype, "role": "test"}))

        with patch("wolts.WOLTS_DIR", tmp_path):
            result = list_wolts()
        assert len(result) == 2
        names = {w["name"] for w in result}
        assert names == {"alpha", "beta"}

    def test_defaults_to_rodent(self, tmp_path):
        """Wolts without a type field should default to rodent."""
        from wolts import list_wolts
        d = tmp_path / "old" / "wolt"
        d.mkdir(parents=True)
        (d / "wolt.json").write_text(json.dumps({"name": "old", "role": "legacy"}))

        with patch("wolts.WOLTS_DIR", tmp_path):
            result = list_wolts()
        assert result[0]["type"] == "rodent"

    def test_skips_invalid_json(self, tmp_path):
        from wolts import list_wolts
        d = tmp_path / "broken" / "wolt"
        d.mkdir(parents=True)
        (d / "wolt.json").write_text("not json {{{")

        with patch("wolts.WOLTS_DIR", tmp_path):
            result = list_wolts()
        assert result == []

    def test_empty_dir(self, tmp_path):
        from wolts import list_wolts
        with patch("wolts.WOLTS_DIR", tmp_path):
            result = list_wolts()
        assert result == []


class TestIsRodent:
    """Unit: rodent type checking."""

    def test_rodent_types(self):
        from wolts import is_rodent
        assert is_rodent("raccoon")
        assert is_rodent("beaver")
        assert is_rodent("otter")
        assert is_rodent("rodent")  # legacy

    def test_non_rodent_types(self):
        from wolts import is_rodent
        assert not is_rodent("wolf")
        assert not is_rodent("dog")
        assert not is_rodent("spider")


class TestFindByType:
    """Unit: filtering wolts by creature type."""

    def test_finds_wolves(self, tmp_path):
        from wolts import find_by_type
        for name, wtype in [("a", "rodent"), ("b", "wolf"), ("c", "rodent")]:
            d = tmp_path / name / "wolt"
            d.mkdir(parents=True)
            (d / "wolt.json").write_text(json.dumps({"name": name, "type": wtype}))

        with patch("wolts.WOLTS_DIR", tmp_path):
            wolves = find_by_type("wolf")
        assert len(wolves) == 1
        assert wolves[0]["name"] == "b"

    def test_no_matches(self, tmp_path):
        from wolts import find_by_type
        d = tmp_path / "a" / "wolt"
        d.mkdir(parents=True)
        (d / "wolt.json").write_text(json.dumps({"name": "a", "type": "rodent"}))

        with patch("wolts.WOLTS_DIR", tmp_path):
            assert find_by_type("wolf") == []


# ---------------------------------------------------------------------------
# Active creature tracking
# ---------------------------------------------------------------------------

class TestActiveCreature:
    """Unit: get/set active creature in woltspace.json."""

    def test_get_when_set(self, tmp_path):
        from wolts import get_active_creature
        config = {"creatures": {"active_wolf": "luna"}}
        (tmp_path / "woltspace.json").write_text(json.dumps(config))

        with patch("wolts.CONFIG_FILE", tmp_path / "woltspace.json"):
            assert get_active_creature("wolf") == "luna"

    def test_get_when_not_set(self, tmp_path):
        from wolts import get_active_creature
        config = {"creatures": {"active_wolf": None}}
        (tmp_path / "woltspace.json").write_text(json.dumps(config))

        with patch("wolts.CONFIG_FILE", tmp_path / "woltspace.json"):
            assert get_active_creature("wolf") is None

    def test_get_when_no_config(self, tmp_path):
        from wolts import get_active_creature
        with patch("wolts.CONFIG_FILE", tmp_path / "nope.json"):
            assert get_active_creature("wolf") is None

    def test_get_non_singleton_returns_none(self, tmp_path):
        from wolts import get_active_creature
        assert get_active_creature("rodent") is None

    def test_set_creates_creatures_section(self, tmp_path):
        from wolts import set_active_creature
        config_file = tmp_path / "woltspace.json"
        config_file.write_text(json.dumps({"telegram": {}}))

        with patch("wolts.CONFIG_FILE", config_file):
            set_active_creature("wolf", "fang")

        config = json.loads(config_file.read_text())
        assert config["creatures"]["active_wolf"] == "fang"

    def test_set_preserves_existing(self, tmp_path):
        from wolts import set_active_creature
        config_file = tmp_path / "woltspace.json"
        config_file.write_text(json.dumps({"telegram": {"active_wolt": "nw"}, "creatures": {"active_dog": "rex"}}))

        with patch("wolts.CONFIG_FILE", config_file):
            set_active_creature("wolf", "luna")

        config = json.loads(config_file.read_text())
        assert config["creatures"]["active_wolf"] == "luna"
        assert config["creatures"]["active_dog"] == "rex"
        assert config["telegram"]["active_wolt"] == "nw"


# ---------------------------------------------------------------------------
# Creature-wolt creation
# ---------------------------------------------------------------------------

class TestCreateCreatureWolt:
    """Unit: create_creature_wolt builds correct directory structure."""

    def test_display_name_is_stored_and_read_back(self, tmp_path):
        import wolts
        from wolts import create_creature_wolt, wolt_display_name

        with patch.object(wolts, "WOLTS_DIR", tmp_path):
            create_creature_wolt("wolter-white", "raccoon", display_name="Wolter  White")
            saved = json.loads((tmp_path / "wolter-white" / "wolt" / "wolt.json").read_text())
            assert saved["name"] == "wolter-white"
            assert saved["display_name"] == "Wolter White"
            assert wolt_display_name("wolter-white") == "Wolter White"
            create_creature_wolt("chip", "otter", display_name="chip")
            plain = json.loads((tmp_path / "chip" / "wolt" / "wolt.json").read_text())
            assert "display_name" not in plain
            assert wolt_display_name("chip") == "chip"
            assert wolt_display_name("nobody") == "nobody"

    def test_starter_site_shows_the_display_name_as_text(self, tmp_path):
        import wolts
        from wolts import create_creature_wolt

        with patch.object(wolts, "WOLTS_DIR", tmp_path):
            create_creature_wolt("tom-jerry", "beaver", display_name="Tom & <Jerry>")
            page = (tmp_path / "tom-jerry" / "wolt" / "site" / "index.html").read_text()
            assert "<title>Tom &amp; &lt;Jerry&gt;</title>" in page
            assert "<Jerry>" not in page
            create_creature_wolt("chip", "otter")
            plain = (tmp_path / "chip" / "wolt" / "site" / "index.html").read_text()
            assert "<title>chip</title>" in plain

    @pytest.mark.parametrize("typed, slug", [
        ("Wolter White", "wolter-white"),
        ("Señor Otter!", "senor-otter"),
        ("  justin   beaver ", "justin-beaver"),
        ("123 go", "go"),
        ("R2-D2", "r2-d2"),
        ("tab\tand\nline", "tab-and-line"),
        ("A Very Long Wolt Name Indeed", "a-very-long-wolt-nam"),
        ("!!!", ""),
        (None, ""),
    ])
    def test_slugify_wolt_name(self, typed, slug):
        from wolts import slugify_wolt_name

        assert slugify_wolt_name(typed) == slug
        assert len(slug) <= 20

    def test_creates_directory_structure(self, tmp_path):
        from wolts import create_creature_wolt
        config_file = tmp_path / "woltspace.json"
        config_file.write_text(json.dumps({}))

        with patch("wolts.WOLTS_DIR", tmp_path), patch("wolts.CONFIG_FILE", config_file):
            result = create_creature_wolt("luna", "wolf", role="Scheduler", description="Pack leader")

        assert result["dir"] == tmp_path / "luna"
        assert result["demoted"] is None
        assert (tmp_path / "luna" / "wolt" / "wolt.json").exists()
        assert (tmp_path / "luna" / "wolt" / "memory" / "identity.md").exists()
        assert (tmp_path / "luna" / "wolt" / "memory" / "context.md").exists()
        assert (tmp_path / "luna" / "wolt" / "memory" / "learnings.md").exists()
        assert (tmp_path / "luna" / "wolt" / "memory" / "archive").is_dir()
        assert (tmp_path / "luna" / ".state").is_dir()

    def test_wolt_json_has_correct_type(self, tmp_path):
        from wolts import create_creature_wolt
        config_file = tmp_path / "woltspace.json"
        config_file.write_text(json.dumps({}))

        with patch("wolts.WOLTS_DIR", tmp_path), patch("wolts.CONFIG_FILE", config_file):
            create_creature_wolt("fang", "wolf", role="Scheduler")

        data = json.loads((tmp_path / "fang" / "wolt" / "wolt.json").read_text())
        assert data["name"] == "fang"
        assert data["type"] == "wolf"
        assert data["role"] == "Scheduler"

    def test_sets_active_creature(self, tmp_path):
        from wolts import create_creature_wolt
        config_file = tmp_path / "woltspace.json"
        config_file.write_text(json.dumps({}))

        with patch("wolts.WOLTS_DIR", tmp_path), patch("wolts.CONFIG_FILE", config_file):
            create_creature_wolt("rex", "dog", role="Lodge companion")

        config = json.loads(config_file.read_text())
        assert config["creatures"]["active_dog"] == "rex"

    def test_demotes_old_singleton(self, tmp_path):
        from wolts import create_creature_wolt
        config_file = tmp_path / "woltspace.json"
        config_file.write_text(json.dumps({"creatures": {"active_wolf": "old"}}))

        # Create existing wolf wolt
        old_dir = tmp_path / "old" / "wolt"
        old_dir.mkdir(parents=True)
        (old_dir / "wolt.json").write_text(json.dumps({"name": "old", "type": "wolf"}))

        with patch("wolts.WOLTS_DIR", tmp_path), patch("wolts.CONFIG_FILE", config_file):
            result = create_creature_wolt("new", "wolf")

        # Old wolf should be demoted to rodent
        old_data = json.loads((tmp_path / "old" / "wolt" / "wolt.json").read_text())
        assert old_data["type"] == "rodent"

        # Return value should report demotion
        assert result["demoted"] == "old"

        # New wolf should be active
        config = json.loads(config_file.read_text())
        assert config["creatures"]["active_wolf"] == "new"

    def test_raises_on_duplicate_name(self, tmp_path):
        from wolts import create_creature_wolt
        config_file = tmp_path / "woltspace.json"
        config_file.write_text(json.dumps({}))

        (tmp_path / "taken").mkdir()

        with patch("wolts.WOLTS_DIR", tmp_path), patch("wolts.CONFIG_FILE", config_file):
            with pytest.raises(ValueError, match="already exists"):
                create_creature_wolt("taken", "wolf")

    def test_raises_on_invalid_type(self, tmp_path):
        from wolts import create_creature_wolt
        config_file = tmp_path / "woltspace.json"
        config_file.write_text(json.dumps({}))

        with patch("wolts.WOLTS_DIR", tmp_path), patch("wolts.CONFIG_FILE", config_file):
            with pytest.raises(ValueError, match="Invalid creature type"):
                create_creature_wolt("test", "dragon")

    def test_rodent_no_singleton_tracking(self, tmp_path):
        from wolts import create_creature_wolt
        config_file = tmp_path / "woltspace.json"
        config_file.write_text(json.dumps({}))

        with patch("wolts.WOLTS_DIR", tmp_path), patch("wolts.CONFIG_FILE", config_file):
            create_creature_wolt("chip", "rodent", role="Builder")

        data = json.loads((tmp_path / "chip" / "wolt" / "wolt.json").read_text())
        assert data["type"] == "rodent"

        # No creatures tracking for rodents
        config = json.loads(config_file.read_text())
        assert "active_rodent" not in config.get("creatures", {})


# ---------------------------------------------------------------------------
# Credential management
# ---------------------------------------------------------------------------

class TestCredentials:
    """Unit: setup_wolt_claude_config manages credential copies correctly."""

    def test_native_host_writes_no_harness_config_or_credentials(
        self, tmp_path, monkeypatch
    ):
        from wolts import setup_wolt_claude_config
        shared_claude = tmp_path / ".claude"
        shared_claude.mkdir()
        (shared_claude / ".credentials.json").write_text('{"token": "host"}')
        wolt_dir = tmp_path / "mywolt"
        wolt_dir.mkdir()
        monkeypatch.setenv("WOLTSPACE_ISOLATION", "host")

        with patch("wolts.WOLTS_DIR", tmp_path), patch(
            "wolts.WOLTSPACE_DIR", tmp_path / "woltspace"
        ):
            setup_wolt_claude_config(wolt_dir, "mywolt")

        assert not (wolt_dir / ".claude").exists()
        assert not (wolt_dir / ".claude.json").exists()

    def test_copies_shared_credentials(self, tmp_path, monkeypatch):
        """Fresh wolt gets a copy (not symlink) of shared creds."""
        monkeypatch.setenv("WOLTSPACE_ISOLATION", "external")
        from wolts import setup_wolt_claude_config
        shared_claude = tmp_path / ".claude"
        shared_claude.mkdir()
        (shared_claude / ".credentials.json").write_text('{"token": "test"}')

        wolt_dir = tmp_path / "mywolt"
        wolt_dir.mkdir()

        with patch("wolts.WOLTS_DIR", tmp_path), patch("wolts.WOLTSPACE_DIR", tmp_path / "woltspace"):
            setup_wolt_claude_config(wolt_dir, "mywolt")

        wolt_creds = wolt_dir / ".claude" / ".credentials.json"
        assert wolt_creds.exists()
        assert not wolt_creds.is_symlink()
        assert wolt_creds.read_text() == '{"token": "test"}'

    def test_replaces_legacy_symlink_with_copy(self, tmp_path, monkeypatch):
        """Legacy symlink gets replaced with a real file."""
        monkeypatch.setenv("WOLTSPACE_ISOLATION", "external")
        from wolts import setup_wolt_claude_config
        shared_claude = tmp_path / ".claude"
        shared_claude.mkdir()
        shared_creds = shared_claude / ".credentials.json"
        shared_creds.write_text('{"token": "test"}')

        wolt_dir = tmp_path / "mywolt"
        claude_dir = wolt_dir / ".claude"
        claude_dir.mkdir(parents=True)

        # Legacy symlink
        creds = claude_dir / ".credentials.json"
        creds.symlink_to(shared_creds)
        assert creds.is_symlink()

        with patch("wolts.WOLTS_DIR", tmp_path), patch("wolts.WOLTSPACE_DIR", tmp_path / "woltspace"):
            setup_wolt_claude_config(wolt_dir, "mywolt")

        assert not creds.is_symlink()
        assert creds.read_text() == '{"token": "test"}'

    def test_preserves_existing_credentials(self, tmp_path):
        """Wolt with its own credentials file is left alone."""
        from wolts import setup_wolt_claude_config
        shared_claude = tmp_path / ".claude"
        shared_claude.mkdir()
        (shared_claude / ".credentials.json").write_text('{"token": "shared"}')

        wolt_dir = tmp_path / "mywolt"
        claude_dir = wolt_dir / ".claude"
        claude_dir.mkdir(parents=True)
        wolt_creds = claude_dir / ".credentials.json"
        wolt_creds.write_text('{"token": "mine"}')

        with patch("wolts.WOLTS_DIR", tmp_path), patch("wolts.WOLTSPACE_DIR", tmp_path / "woltspace"):
            setup_wolt_claude_config(wolt_dir, "mywolt")

        assert wolt_creds.read_text() == '{"token": "mine"}'

    def test_no_shared_creds_no_copy(self, tmp_path):
        """No shared creds file means no credentials created."""
        from wolts import setup_wolt_claude_config
        wolt_dir = tmp_path / "mywolt"
        wolt_dir.mkdir()

        with patch("wolts.WOLTS_DIR", tmp_path), patch("wolts.WOLTSPACE_DIR", tmp_path / "woltspace"):
            setup_wolt_claude_config(wolt_dir, "mywolt")

        wolt_creds = wolt_dir / ".claude" / ".credentials.json"
        assert not wolt_creds.exists()
        assert not wolt_creds.is_symlink()


# ---------------------------------------------------------------------------
# Dog identity loading in core.py
# ---------------------------------------------------------------------------

class TestDogIdentity:
    """Unit: bot loads dog identity from dog-wolt."""

    def test_loads_from_dog_wolt(self, tmp_path):
        from bot.core import _load_dog_identity
        # Set up dog-wolt
        dog_dir = tmp_path / "rex" / "wolt" / "memory"
        dog_dir.mkdir(parents=True)
        (dog_dir / "identity.md").write_text("# Rex\n\nI'm Rex. Loyal. Fast.")

        with patch("wolts.WOLTS_DIR", tmp_path), \
             patch("wolts.CONFIG_FILE", tmp_path / "woltspace.json"), \
             patch("bot.core.WOLTS_DIR", tmp_path), \
             patch("bot.core.get_active_creature", return_value="rex"):
            result = _load_dog_identity()
        assert "Rex" in result
        assert "Loyal" in result

    def test_returns_none_when_no_dog(self):
        from bot.core import _load_dog_identity
        with patch("bot.core.get_active_creature", return_value=None):
            assert _load_dog_identity() is None

    def test_returns_none_when_no_identity_file(self, tmp_path):
        from bot.core import _load_dog_identity
        # Dog-wolt exists but no identity.md
        (tmp_path / "rex" / "wolt" / "memory").mkdir(parents=True)

        with patch("bot.core.WOLTS_DIR", tmp_path), \
             patch("bot.core.get_active_creature", return_value="rex"):
            assert _load_dog_identity() is None


# ---------------------------------------------------------------------------
# Session spawning (container/lib/sessions.py)
# ---------------------------------------------------------------------------

class TestSessionNaming:
    """Unit: session name generation."""

    def test_session_name_format(self):
        from sessions import session_name
        name = session_name("neowolt")
        parts = name.split("-")
        assert parts[0] == "neowolt"
        assert len(parts) == 4  # prefix-adj-noun-hex
        assert len(parts[3]) == 6  # 6-char hex

    def test_session_name_uses_prefix(self):
        from sessions import session_name
        name = session_name("UXwolt")
        assert name.startswith("UXwolt-")


class TestStartSession:
    """Unit: start_session validates wolt and spawns correctly."""

    def test_rejects_unknown_wolt(self, tmp_path):
        from sessions import start_session
        with patch("sessions.WOLTS_DIR", tmp_path):
            with pytest.raises(ValueError, match="not found"):
                start_session(wolt="nonexistent", prompt="hey")

    def test_resolves_wolt_dir(self, tmp_path, fake_runtime):
        from sessions import start_session
        # Create a valid wolt dir
        (tmp_path / "mywolt").mkdir()
        with patch("sessions.WOLTS_DIR", tmp_path):
            result = start_session(wolt="mywolt", prompt="hey")
            assert result["wolt"] == "mywolt"
            assert result["name"].startswith("mywolt-")
            # Verify the session was spawned in the right working dir
            session_id, cwd, command = fake_runtime.last_spawn
            assert session_id == result["name"]
            assert cwd == str(tmp_path / "mywolt")
            assert command

    def test_persists_runtime_handle(self, tmp_path, fake_runtime):
        """The spawned pane is recorded on the session so later ops target it."""
        from sessions import SessionRegistry, start_session
        (tmp_path / "mywolt").mkdir()
        with patch("sessions.WOLTS_DIR", tmp_path):
            result = start_session(wolt="mywolt", prompt="hey")
            stored = SessionRegistry(tmp_path).get(result["name"], check_alive=False)
            assert stored["runtime"]["pane_id"] == "%1"
            assert stored["runtime"]["tmux_session_name"] == result["name"]

    def test_creature_sets_model(self, tmp_path, fake_runtime):
        from sessions import start_session
        (tmp_path / "mywolt").mkdir()
        with patch("sessions.WOLTS_DIR", tmp_path):
            result = start_session(wolt="mywolt", creature="raccoon")
            assert result["creature"] == "raccoon"
            assert result["model"] == "opus"

    def test_app_creates_subdir(self, tmp_path, fake_runtime):
        from sessions import start_session
        (tmp_path / "mywolt").mkdir()
        with patch("sessions.WOLTS_DIR", tmp_path):
            result = start_session(wolt="mywolt", app="myapp")
            assert result["app"] == "myapp"
            assert (tmp_path / "mywolt" / "wolt" / "apps" / "myapp").is_dir()
            # the app session runs inside the app subdir, not the wolt root
            assert fake_runtime.last_spawn[1] == str(tmp_path / "mywolt" / "wolt" / "apps" / "myapp")


# ---------------------------------------------------------------------------
# Boot-time skill/CLAUDE.md derivation (woltspace.container_entrypoint)
# ---------------------------------------------------------------------------

def _load_entrypoint():
    """The container entrypoint — boot's derivation steps live in the package."""
    from woltspace import container_entrypoint

    return container_entrypoint


class TestDeriveWorktuiSkill:
    """Unit: derive_worktui_skill regenerates the skill from worktui's bundled copy."""

    BUNDLED = "---\nname: worktui\ndescription: Orchestrate sessions.\n---\n\n# worktui\n\nwt spawn / wt send / wt read / wt kill\n"

    def _make_worktui(self, tmp_path):
        worktui = tmp_path / "worktui"
        skill = worktui / "skills" / "worktui"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text(self.BUNDLED)
        return worktui

    def test_derives_from_bundled_skill(self, tmp_path):
        mod = _load_entrypoint()
        woltspace = tmp_path / "woltspace"
        worktui = self._make_worktui(tmp_path)

        mod.derive_worktui_skill(woltspace, worktui)

        derived = (woltspace / "container" / "skills" / "worktui" / "SKILL.md").read_text()
        # Frontmatter name normalised to the directory name, rest kept
        assert "name: worktui\n" in derived
        assert "description: Orchestrate sessions." in derived
        assert "wt spawn / wt send / wt read / wt kill" in derived
        # Woltspace-specific notes appended
        assert "WORKTUI_DIR=/workspace/wolts/.worktui" in derived

    def test_noop_when_worktui_missing(self, tmp_path):
        mod = _load_entrypoint()
        woltspace = tmp_path / "woltspace"

        mod.derive_worktui_skill(woltspace, tmp_path / "nope")

        assert not (woltspace / "container" / "skills" / "worktui").exists()

    def test_replaces_stale_derived_copy(self, tmp_path):
        mod = _load_entrypoint()
        woltspace = tmp_path / "woltspace"
        stale = woltspace / "container" / "skills" / "worktui"
        stale.mkdir(parents=True)
        (stale / "SKILL.md").write_text("old hand-written copy")
        (stale / "extra.md").write_text("leftover")
        worktui = self._make_worktui(tmp_path)

        mod.derive_worktui_skill(woltspace, worktui)

        derived_dir = woltspace / "container" / "skills" / "worktui"
        assert "wt spawn" in (derived_dir / "SKILL.md").read_text()
        assert not (derived_dir / "extra.md").exists()

    def test_derived_skill_syncs_to_wolts(self, tmp_path):
        """End-to-end: derive + sync gives wolts worktui's CURRENT skill."""
        mod = _load_entrypoint()
        woltspace = tmp_path / "woltspace"
        worktui = self._make_worktui(tmp_path)
        wolts = tmp_path / "wolts"
        (wolts / "alpha" / ".claude" / "skills").mkdir(parents=True)

        mod.derive_worktui_skill(woltspace, worktui)
        # The control plane's own sync is what carries it out to the wolts.
        from skills_sync import sync_all_wolt_skills
        sync_all_wolt_skills(woltspace, wolts)

        synced = (wolts / "alpha" / ".claude" / "skills" / "woltspace-worktui" / "SKILL.md").read_text()
        assert "wt spawn / wt send / wt read / wt kill" in synced
        # Delivered under the copy path, so both of its names — directory and
        # frontmatter — are the prefixed one. claude reads one, codex the other.
        assert "name: woltspace-worktui\n" in synced


class TestWorktuiCommand:
    """The agent-callable wt command must not depend on the active wolt's HOME."""

    def test_wrapper_uses_image_owned_worktui_path(self):
        wrapper = Path(__file__).resolve().parent.parent / "container" / "bin" / "wt"
        text = wrapper.read_text()

        assert os.access(wrapper, os.X_OK)
        assert "/home/node/worktui/src/index.tsx" in text
        assert "~/worktui" not in text
        assert "$HOME/worktui" not in text


class TestSyncClaudeMdPlatformSection:
    """Unit: sync_claude_md_platform_section manages the platform block in CLAUDE.md."""

    def test_prepends_to_existing_claude_md(self, tmp_path):
        mod = _load_entrypoint()
        wolts = tmp_path / "wolts"
        wolt = wolts / "alpha"
        wolt.mkdir(parents=True)
        (wolt / "CLAUDE.md").write_text("# Alpha\n\nMy wolt stuff.\n")

        woltspace = tmp_path / "woltspace"
        # Make wolts.py importable
        lib = woltspace / "container" / "lib"
        lib.mkdir(parents=True)
        import shutil
        shutil.copy2(Path(__file__).resolve().parent.parent / "container" / "lib" / "wolts.py", lib / "wolts.py")

        mod.sync_claude_md_platform_section(wolts, woltspace)

        content = (wolt / "CLAUDE.md").read_text()
        assert "<!-- WOLTSPACE:BEGIN" in content
        assert "<!-- WOLTSPACE:END -->" in content
        assert "# Alpha" in content
        assert "My wolt stuff." in content
        # Platform section comes first
        assert content.index("WOLTSPACE:BEGIN") < content.index("# Alpha")

    def test_replaces_existing_platform_section(self, tmp_path):
        mod = _load_entrypoint()
        wolts = tmp_path / "wolts"
        wolt = wolts / "alpha"
        wolt.mkdir(parents=True)
        (wolt / "CLAUDE.md").write_text(
            "<!-- WOLTSPACE:BEGIN — auto-managed, do not edit -->\nOLD STUFF\n<!-- WOLTSPACE:END -->\n\n# Alpha\n"
        )

        woltspace = tmp_path / "woltspace"
        lib = woltspace / "container" / "lib"
        lib.mkdir(parents=True)
        import shutil
        shutil.copy2(Path(__file__).resolve().parent.parent / "container" / "lib" / "wolts.py", lib / "wolts.py")

        mod.sync_claude_md_platform_section(wolts, woltspace)

        content = (wolt / "CLAUDE.md").read_text()
        assert "OLD STUFF" not in content
        assert "DO NOT edit files outside" in content
        assert "WOLTSPACE_NOTIFY_<16_RANDOM_HEX>" in content
        assert "WOLTSPACE_NOTIFY_7F3A91C2" not in content
        assert "# Alpha" in content

    def test_the_block_says_a_wolt_can_send_a_file_and_answer_by_voice(self, tmp_path):
        """And the template a new wolt starts from says it in the same words."""
        mod = _load_entrypoint()
        repo = Path(__file__).resolve().parent.parent
        wolts = tmp_path / "wolts"
        wolt = wolts / "alpha"
        wolt.mkdir(parents=True)
        (wolt / "CLAUDE.md").write_text("# Alpha\n")

        woltspace = tmp_path / "woltspace"
        lib = woltspace / "container" / "lib"
        lib.mkdir(parents=True)
        import shutil
        shutil.copy2(repo / "container" / "lib" / "wolts.py", lib / "wolts.py")

        mod.sync_claude_md_platform_section(wolts, woltspace)

        synced = (wolt / "CLAUDE.md").read_text()
        template = (repo / "template" / "CLAUDE.md").read_text()
        for sentence in (
            "To send a file, add `--file PATH`: `notify --file report.html <<'...'`.\n"
            "One file per call; the notify skill has the details.\n",
            "To answer by voice, add `--speak`: the lodge reads your message aloud and sends\n"
            "it as a voice note. `--voice PATH` sends audio you already have as one.\n",
        ):
            assert sentence in synced
            assert sentence in template

    def test_the_block_sends_a_wolt_to_the_docs_first(self):
        """Every wolt reads this at the start; the template says it in the same words."""
        repo = Path(__file__).resolve().parent.parent
        rule = [line for line in (repo / "template" / "CLAUDE.md").read_text().splitlines()
                if line.startswith("- **Read the docs before you answer about Woltspace**")]
        assert len(rule) == 1
        assert "https://docs.woltspace.com" in rule[0]
        assert "woltspace guide skill" in rule[0]
        assert (repo / "container" / "skills" / "guide" / "SKILL.md").is_file()
        assert rule[0] + "\n" in (repo / "container" / "lib" / "wolts.py").read_text()

    def test_skips_wolts_without_claude_md(self, tmp_path):
        mod = _load_entrypoint()
        wolts = tmp_path / "wolts"
        (wolts / "alpha").mkdir(parents=True)
        # No CLAUDE.md — should not raise

        woltspace = tmp_path / "woltspace"
        lib = woltspace / "container" / "lib"
        lib.mkdir(parents=True)
        import shutil
        shutil.copy2(Path(__file__).resolve().parent.parent / "container" / "lib" / "wolts.py", lib / "wolts.py")

        mod.sync_claude_md_platform_section(wolts, woltspace)
        assert not (wolts / "alpha" / "CLAUDE.md").exists()


class TestSetupWoltSkillsOnly:
    """Unit: a seeded wolt gets the platform skills under their delivered names."""

    def test_seeds_platform_skills_under_the_legacy_prefix(self, tmp_path):
        from wolts import setup_wolt_claude_config

        woltspace = tmp_path / "woltspace"
        skills_src = woltspace / "container" / "skills"
        (skills_src / "notify").mkdir(parents=True)
        (skills_src / "notify" / "SKILL.md").write_text("notify")
        # The plugin manifest is not a skill and must never be delivered as one.
        (skills_src / ".claude-plugin").mkdir()
        (skills_src / ".claude-plugin" / "plugin.json").write_text("{}")

        wolt_dir = tmp_path / "mywolt"
        wolt_dir.mkdir()

        with patch("wolts.WOLTS_DIR", tmp_path), patch("wolts.WOLTSPACE_DIR", woltspace):
            setup_wolt_claude_config(wolt_dir, "mywolt")

        skills_dir = wolt_dir / ".claude" / "skills"
        assert (skills_dir / "woltspace-notify" / "SKILL.md").exists()
        assert not (skills_dir / "notify").exists()
        assert not (skills_dir / ".claude-plugin").exists()
        assert not (skills_dir / "woltspace-.claude-plugin").exists()
