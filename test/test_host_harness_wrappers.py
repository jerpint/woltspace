"""Native harness wrappers preserve host authentication and configuration."""

import os
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize(
    "wrapper,binary",
    [
        ("wclaude", "claude"),
        ("wcodex", "codex"),
        ("wopencode", "opencode"),
        ("wpi", "pi"),
        ("wagy", "agy"),
    ],
)
def test_host_wrapper_preserves_home_and_writes_no_wolt_credentials(
    wrapper, binary, tmp_path
):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    probe = fake_bin / binary
    probe.write_text(
        "#!/bin/sh\n"
        "printf 'HOME=%s\\n' \"$HOME\"\n"
        "printf 'CODEX_HOME=%s\\n' \"${CODEX_HOME:-}\"\n"
        "printf 'XDG_DATA_HOME=%s\\n' \"${XDG_DATA_HOME:-}\"\n"
    )
    probe.chmod(0o755)

    host_home = tmp_path / "host-home"
    host_home.mkdir()
    wolt_home = tmp_path / "wolt-home"
    wolt_home.mkdir()
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "HOME": str(host_home),
        "CODEX_HOME": str(host_home / "custom-codex"),
        "XDG_DATA_HOME": str(host_home / "custom-data"),
        "WOLTSPACE_ISOLATION": "host",
        "WOLTSPACE_WOLT_HOME": str(wolt_home),
    }
    result = subprocess.run(
        [str(ROOT / "container" / "bin" / wrapper)],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )

    assert f"HOME={host_home}" in result.stdout
    assert f"CODEX_HOME={host_home / 'custom-codex'}" in result.stdout
    assert f"XDG_DATA_HOME={host_home / 'custom-data'}" in result.stdout
    assert list(wolt_home.iterdir()) == []


def test_pi_external_wrapper_isolates_state_and_copies_seed(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    probe = fake_bin / "pi"
    probe.write_text(
        "#!/bin/sh\n"
        "printf 'HOME=%s\\n' \"$HOME\"\n"
        "printf 'PI_DIR=%s\\n' \"$PI_CODING_AGENT_DIR\"\n"
        "printf 'PI_SESSIONS=%s\\n' \"$PI_CODING_AGENT_SESSION_DIR\"\n"
        "printf 'ARGS=%s\\n' \"$*\"\n"
    )
    probe.chmod(0o755)

    wolt_home = tmp_path / "wolt-home"
    (wolt_home / ".claude" / "skills").mkdir(parents=True)
    (wolt_home / "CLAUDE.md").write_text("# Test wolt\n")
    shared = tmp_path / "shared-auth.json"
    shared.write_text('{"openrouter":"secret-marker"}\n')

    # The production seed path is fixed by the container mount. Replace that
    # one line in a private wrapper copy so this test never touches /workspace.
    wrapper = tmp_path / "wpi"
    source = (ROOT / "container" / "bin" / "wpi").read_text()
    source = source.replace(
        'SHARED_AUTH="/workspace/wolts/.pi/agent/auth.json"',
        f'SHARED_AUTH="{shared}"',
    )
    wrapper.write_text(source)
    wrapper.chmod(0o755)

    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "WOLTSPACE_ISOLATION": "external",
        "WOLTSPACE_WOLT_HOME": str(wolt_home),
    }
    result = subprocess.run(
        [str(wrapper), "--version"], env=env, cwd=wolt_home,
        capture_output=True, text=True, check=True,
    )

    assert f"HOME={wolt_home}" in result.stdout
    assert f"PI_DIR={wolt_home / '.pi' / 'agent'}" in result.stdout
    assert f"PI_SESSIONS={wolt_home / '.pi' / 'agent' / 'sessions'}" in result.stdout
    assert f"ARGS=--skill {wolt_home / '.claude' / 'skills'} --version" in result.stdout
    assert (wolt_home / ".pi" / "agent" / "auth.json").read_text() == shared.read_text()
    assert (wolt_home / "AGENTS.md").resolve() == (wolt_home / "CLAUDE.md")
    assert (wolt_home / ".agents" / "skills").resolve() == (wolt_home / ".claude" / "skills")


@pytest.mark.parametrize("isolation", ["host", "external"])
def test_hermes_wrapper_gives_each_wolt_its_own_hermes_home(isolation, tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    probe = fake_bin / "hermes"
    probe.write_text(
        "#!/bin/sh\n"
        "printf 'HOME=%s\\n' \"$HOME\"\n"
        "printf 'HERMES_HOME=%s\\n' \"$HERMES_HOME\"\n"
        "printf 'ARGS=%s\\n' \"$*\"\n"
    )
    probe.chmod(0o755)

    host_home = tmp_path / "host-home"
    host_home.mkdir()
    wolt_home = tmp_path / "wolt home"
    (wolt_home / ".claude" / "skills").mkdir(parents=True)
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "HOME": str(host_home),
        "WOLTSPACE_ISOLATION": isolation,
        "WOLTSPACE_WOLT_HOME": str(wolt_home),
    }
    result = subprocess.run(
        [str(ROOT / "container" / "bin" / "whermes"), "chat", "--yolo"],
        env=env, cwd=wolt_home, capture_output=True, text=True, check=True,
    )

    expected_home = host_home if isolation == "host" else wolt_home
    hermes_home = wolt_home / ".hermes"
    assert f"HOME={expected_home}" in result.stdout
    assert f"HERMES_HOME={hermes_home}" in result.stdout
    assert "ARGS=chat --yolo" in result.stdout
    config = (hermes_home / "config.yaml").read_text()
    assert f"external_dirs: ['{wolt_home / '.claude' / 'skills'}']" in config
    assert "memory_enabled: false" in config
    assert "busy_input_mode: queue" in config
    assert "Woltspace lodge" in (hermes_home / "SOUL.md").read_text()
    # Nothing credential-shaped is written into the wolt.
    assert sorted(p.name for p in hermes_home.iterdir()) == ["SOUL.md", "config.yaml"]


def test_hermes_wrapper_keeps_an_existing_soul(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "hermes").write_text("#!/bin/sh\nexit 0\n")
    (fake_bin / "hermes").chmod(0o755)
    wolt_home = tmp_path / "wolt"
    (wolt_home / ".hermes").mkdir(parents=True)
    (wolt_home / ".hermes" / "SOUL.md").write_text("custom\n")
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "WOLTSPACE_ISOLATION": "host",
        "WOLTSPACE_WOLT_HOME": str(wolt_home),
    }
    subprocess.run([str(ROOT / "container" / "bin" / "whermes")], env=env,
                   cwd=wolt_home, check=True)
    assert (wolt_home / ".hermes" / "SOUL.md").read_text() == "custom\n"


def test_pi_host_wrapper_hands_over_only_the_wolt_skills(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "pi").write_text("#!/bin/sh\nprintf 'ARGS=%s\\n' \"$*\"\n")
    (fake_bin / "pi").chmod(0o755)
    wolt_home = tmp_path / "wolt home"
    (wolt_home / ".claude" / "skills").mkdir(parents=True)
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "WOLTSPACE_ISOLATION": "host",
        "WOLTSPACE_WOLT_HOME": str(wolt_home),
    }
    result = subprocess.run(
        [str(ROOT / "container" / "bin" / "wpi"), "--no-approve"],
        env=env, cwd=tmp_path, capture_output=True, text=True, check=True,
    )
    assert result.stdout.strip() == (
        f"ARGS=--skill {wolt_home / '.claude' / 'skills'} --no-approve"
    )


def test_hermes_wrapper_quotes_odd_paths_and_never_writes_through_links(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "hermes").write_text("#!/bin/sh\nexit 0\n")
    (fake_bin / "hermes").chmod(0o755)
    wolt_home = tmp_path / "it's a \"wolt\""
    hermes_home = wolt_home / ".hermes"
    hermes_home.mkdir(parents=True)
    outside = tmp_path / "outside.txt"
    outside.write_text("keep\n")
    (hermes_home / "config.yaml").symlink_to(outside)
    (hermes_home / "SOUL.md").symlink_to(tmp_path / "dangling")
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "WOLTSPACE_ISOLATION": "host",
        "WOLTSPACE_WOLT_HOME": str(wolt_home),
    }
    subprocess.run([str(ROOT / "container" / "bin" / "whermes")], env=env,
                   cwd=tmp_path, check=True)

    assert outside.read_text() == "keep\n"
    assert not (tmp_path / "dangling").exists()
    assert not (hermes_home / "config.yaml").is_symlink()
    assert not (hermes_home / "SOUL.md").is_symlink()
    # YAML single-quoted scalar: the only escape is a doubled quote.
    quoted = str(wolt_home / ".claude" / "skills").replace("'", "''")
    assert f"external_dirs: ['{quoted}']" in (hermes_home / "config.yaml").read_text()


def test_hermes_wrapper_merges_host_config_and_loads_host_dotenv_without_copying_secrets(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    probe = fake_bin / "hermes"
    probe.write_text(
        "#!/bin/sh\n"
        "printf 'FEATHER=%s\\n' \"$FEATHERLESS_API_KEY\"\n"
        "printf 'CUSTOM_REF=%s\\n' \"$CUSTOM_OR_TOKEN\"\n"
        "printf 'EXISTING=%s\\n' \"$OPENROUTER_API_KEY\"\n"
        "printf 'BLOCKED_PY=%s\\n' \"$PYTHONPATH\"\n"
        "printf 'BLOCKED_LD=%s\\n' \"$LD_PRELOAD\"\n"
        "printf 'BLOCKED_NODE=%s\\n' \"$NODE_OPTIONS\"\n"
        "printf 'BLOCKED_GH=%s\\n' \"$GITHUB_TOKEN\"\n"
    )
    probe.chmod(0o755)

    host_home = tmp_path / "host-home"
    (host_home / ".hermes").mkdir(parents=True)
    (host_home / ".hermes" / ".env").write_text(
        "# comment\n"
        "FEATHERLESS_API_KEY='fl-secret-123'\n"
        "CUSTOM_OR_TOKEN='ref-secret-456'\n"
        "OPENROUTER_API_KEY='should-not-override'\n"
        "PYTHONPATH='/evil/py'\n"
        "LD_PRELOAD='/evil/lib.so'\n"
        "NODE_OPTIONS='--require /evil.js'\n"
        "HERMES_HOME='/evil/home'\n"
        "GITHUB_TOKEN='ghp_not_a_provider'\n"
    )
    (host_home / ".hermes" / "config.yaml").write_text(
        "providers:\n"
        "  featherless:\n"
        "    api: https://api.featherless.ai/v1\n"
        "    key_env: CUSTOM_OR_TOKEN\n"
        "    api_key: inline-provider-secret\n"
        "    extra_headers:\n"
        "      Authorization: Bearer inline-header-secret\n"
        "      X-Custom: keep-me\n"
        "custom_providers:\n"
        "  - name: local\n"
        "    base_url: http://127.0.0.1:8000/v1\n"
        "    api_key: inline-custom-secret\n"
        "model:\n"
        "  provider: featherless\n"
        "  default: Qwen/Qwen2.5-72B-Instruct\n"
        "  api_key: inline-model-secret\n"
        "memory:\n"
        "  memory_enabled: true\n"
        "skills:\n"
        "  external_dirs:\n"
        "    - /custom/skills\n"
    )

    wolt_home = tmp_path / "wolt"
    (wolt_home / ".claude" / "skills").mkdir(parents=True)
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "HOME": str(host_home),
        "OPENROUTER_API_KEY": "already-set",
        "WOLTSPACE_ISOLATION": "host",
        "WOLTSPACE_WOLT_HOME": str(wolt_home),
    }
    for drop in ("HERMES_HOME", "FEATHERLESS_API_KEY", "CUSTOM_OR_TOKEN",
                 "PYTHONPATH", "LD_PRELOAD", "NODE_OPTIONS", "GITHUB_TOKEN"):
        env.pop(drop, None)

    result = subprocess.run(
        [str(ROOT / "container" / "bin" / "whermes"), "chat"],
        env=env, cwd=wolt_home, capture_output=True, text=True, check=True,
    )
    assert "FEATHER=fl-secret-123" in result.stdout
    assert "CUSTOM_REF=ref-secret-456" in result.stdout
    assert "EXISTING=already-set" in result.stdout
    # Runtime / unrelated vars in ~/.hermes/.env are never exported into the session.
    assert "BLOCKED_PY=\n" in result.stdout
    assert "BLOCKED_LD=\n" in result.stdout
    assert "BLOCKED_NODE=\n" in result.stdout
    assert "BLOCKED_GH=\n" in result.stdout

    hermes_home = wolt_home / ".hermes"
    # Native mode never copies .env or auth.json into the wolt directory.
    assert sorted(p.name for p in hermes_home.iterdir()) == ["SOUL.md", "config.yaml"]
    merged = (hermes_home / "config.yaml").read_text()
    assert "https://api.featherless.ai/v1" in merged
    assert "Qwen/Qwen2.5-72B-Instruct" in merged
    assert "X-Custom: keep-me" in merged
    assert "/custom/skills" in merged
    assert str(wolt_home / ".claude" / "skills") in merged
    assert "memory_enabled: false" in merged
    assert "user_profile_enabled: false" in merged
    assert "busy_input_mode: queue" in merged
    # Inline secrets from host config.yaml are stripped before writing into the wolt.
    for leaked in ("inline-provider-secret", "inline-header-secret",
                   "inline-custom-secret", "inline-model-secret"):
        assert leaked not in merged


def test_hermes_wrapper_seeds_and_refreshes_shared_auth_in_container_mode(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "hermes").write_text("#!/bin/sh\nexit 0\n")
    (fake_bin / "hermes").chmod(0o755)

    wolts_dir = tmp_path / "wolts"
    shared = wolts_dir / ".hermes"
    shared.mkdir(parents=True)
    (shared / "auth.json").write_text('{"token":"seed-v1"}\n')
    (shared / "config.yaml").write_text("model:\n  default: custom-model\n  api_key: nope\n")

    wolt_home = wolts_dir / "hermy"
    (wolt_home / ".claude" / "skills").mkdir(parents=True)
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "WOLTSPACE_ISOLATION": "external",
        "WOLTSPACE_WOLTS_DIR": str(wolts_dir),
        "WOLTSPACE_WOLT_HOME": str(wolt_home),
    }
    subprocess.run(
        [str(ROOT / "container" / "bin" / "whermes"), "chat"],
        env=env, cwd=wolt_home, check=True,
    )
    auth = wolt_home / ".hermes" / "auth.json"
    assert auth.is_file() and not auth.is_symlink()
    assert auth.read_text() == '{"token":"seed-v1"}\n'
    cfg = (wolt_home / ".hermes" / "config.yaml").read_text()
    assert "custom-model" in cfg and "nope" not in cfg

    # Newer shared auth refreshes the wolt's copy atomically after token rotation.
    (shared / "auth.json").write_text('{"token":"seed-v2"}\n')
    future = auth.stat().st_mtime + 10
    os.utime(shared / "auth.json", (future, future))
    subprocess.run(
        [str(ROOT / "container" / "bin" / "whermes"), "chat"],
        env=env, cwd=wolt_home, check=True,
    )
    assert auth.read_text() == '{"token":"seed-v2"}\n'


@pytest.mark.parametrize("extra_args", [
    ["--settings", '{"agentMode":"","toolPermission":"request-review"}'],
    ["--mode", "auto", "--settings", '{"agentMode":"auto","toolPermission":"request-review","enableTerminalSandbox":true}'],
    ["--dangerously-skip-permissions", "--settings", '{"agentMode":"accept-edits","toolPermission":"always-proceed","artifactReviewPolicy":"always-proceed","enableTerminalSandbox":false}'],
])
def test_wagy_passes_permission_flags_and_settings_verbatim_without_touching_host_config(
    tmp_path, extra_args
):
    import json
    import sys

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    probe = fake_bin / "agy"
    probe.write_text(f"#!{sys.executable}\nimport json, sys\nprint(json.dumps(sys.argv[1:]))\n")
    probe.chmod(0o755)

    host_home = tmp_path / "host-home"
    settings_file = host_home / ".gemini" / "antigravity-cli" / "settings.json"
    settings_file.parent.mkdir(parents=True)
    hostile = '{"toolPermission":"strict","agentMode":"plan"}\n'
    settings_file.write_text(hostile)

    wolt_home = tmp_path / "wolt-home"
    wolt_home.mkdir()
    workdir = tmp_path / "repo"
    workdir.mkdir()

    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
        "HOME": str(host_home),
        "WOLTSPACE_ISOLATION": "host",
        "WOLTSPACE_WOLT_HOME": str(wolt_home),
    }
    result = subprocess.run(
        [str(ROOT / "container" / "bin" / "wagy"), *extra_args],
        env=env, cwd=workdir, capture_output=True, text=True, check=True,
    )
    forwarded = json.loads(result.stdout)
    assert forwarded == ["--add-dir", str(wolt_home), *extra_args]
    assert settings_file.read_text() == hostile



def _wagy_in(tmp_path):
    """wagy with its image home moved under tmp_path, and a no-op agy."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "agy").write_text("#!/bin/sh\nexit 0\n")
    (fake_bin / "agy").chmod(0o755)
    mount = tmp_path / "mount" / ".gemini"
    (mount / "antigravity-config").mkdir(parents=True)
    (mount / "antigravity-cli").mkdir(parents=True)
    (mount / "antigravity-cli" / "antigravity-oauth-token").write_text("tok")
    image_home = tmp_path / "image-home"
    (image_home / ".config").mkdir(parents=True)
    (image_home / ".gemini").symlink_to(mount)
    (image_home / ".config" / "antigravity").symlink_to(mount / "antigravity-config")
    script = tmp_path / "wagy"
    script.write_text((ROOT / "container" / "bin" / "wagy").read_text().replace(
        "IMAGE_HOME=/home/node", f"IMAGE_HOME={image_home}"))
    script.chmod(0o755)

    def run(home, isolation="external"):
        env = {**os.environ, "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
               "HOME": str(home), "WOLTSPACE_ISOLATION": isolation,
               "WOLTSPACE_WOLTS_DIR": str(tmp_path),
               "WOLTSPACE_WOLT_HOME": str(home)}
        return subprocess.Popen([str(script)], env=env, cwd=home,
                                stderr=subprocess.PIPE, text=True)
    return mount, run


def test_wagy_creates_real_dirs_and_seeds_container_wolt_home(tmp_path):
    _, run = _wagy_in(tmp_path)
    home = tmp_path / "wolt"
    (home / "wolt").mkdir(parents=True)
    (home / "wolt" / "wolt.json").write_text('{"name":"wolt"}\n')
    assert run(home).wait() == 0
    assert (home / ".gemini").is_dir() and not (home / ".gemini").is_symlink()
    assert (home / ".config" / "antigravity").is_dir() and not (home / ".config" / "antigravity").is_symlink()
    assert (home / ".gemini" / "antigravity-cli" / "antigravity-oauth-token").read_text() == "tok"


def test_wagy_replaces_old_symlinks_and_keeps_real_dir_content(tmp_path):
    mount, run = _wagy_in(tmp_path)
    home = tmp_path / "wolt"
    (home / "wolt").mkdir(parents=True)
    (home / "wolt" / "wolt.json").write_text('{"name":"wolt"}\n')
    (home / ".gemini").mkdir(parents=True)
    (home / ".gemini" / "keep.txt").write_text("ok")
    (home / ".config").mkdir()
    (home / ".config" / "antigravity").symlink_to(mount / "antigravity-config")
    assert run(home).wait() == 0
    assert (home / ".gemini").is_dir() and not (home / ".gemini").is_symlink()
    assert (home / ".gemini" / "keep.txt").read_text() == "ok"
    assert (home / ".config" / "antigravity").is_dir() and not (home / ".config" / "antigravity").is_symlink()


def test_wagy_leaves_a_host_home_alone(tmp_path):
    _, run = _wagy_in(tmp_path)
    home = tmp_path / "host"
    home.mkdir()
    assert run(home, isolation="host").wait() == 0
    assert list(home.iterdir()) == []


def test_wagy_sessions_starting_together_never_link_inside_the_mount(tmp_path):
    mount, run = _wagy_in(tmp_path)
    homes = [tmp_path / f"wolt{i}" for i in range(10)]
    procs = []
    for home in homes:
        (home / "wolt").mkdir(parents=True)
        (home / "wolt" / "wolt.json").write_text('{"name":"wolt"}\n')
        procs += [run(home) for _ in range(3)]
    assert [p.wait() for p in procs] == [0] * len(procs)
    assert sorted(p.name for p in mount.iterdir()) == ["antigravity-cli", "antigravity-config"]
    assert list((mount / "antigravity-config").iterdir()) == []
    for home in homes:
        assert (home / ".gemini").is_dir() and not (home / ".gemini").is_symlink()
        assert (home / ".gemini" / "antigravity-cli" / "antigravity-oauth-token").read_text() == "tok"
