"""Tests for per-wolt Antigravity home (wagy, boot migration, backup/outbox, archive)."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
WAGY = REPO_ROOT / "container" / "bin" / "wagy"

if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))
if str(REPO_ROOT / "container" / "lib") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "container" / "lib"))

import outbox
from woltspace import agy_migrate, backup, session_archive


def _make_fake_agy(bin_dir: Path) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    agy = bin_dir / "agy"
    agy.write_text(
        "#!/bin/bash\n"
        "printf 'HOME=%s\\n' \"$HOME\"\n"
        "printf 'GIT_CONFIG_GLOBAL=%s\\n' \"${GIT_CONFIG_GLOBAL:-}\"\n"
        "printf 'ARGS=%s\\n' \"$*\"\n",
        encoding="utf-8",
    )
    agy.chmod(0o755)
    return agy


def _setup_wagy_env(tmp_path: Path) -> dict[str, Path]:
    wolts = tmp_path / "wolts"
    seed = wolts / ".gemini"
    (seed / "antigravity-cli" / "cache").mkdir(parents=True)
    (seed / "antigravity-config").mkdir(parents=True)
    (seed / "config").mkdir(parents=True)
    (seed / "antigravity-cli" / "antigravity-oauth-token").write_text("seed-token-1", encoding="utf-8")
    (seed / "antigravity-cli" / "cache" / "onboarding.json").write_text(
        json.dumps({
            "onboardingComplete": True,
            "consumerOnboardingComplete": True,
            "enterpriseOnboardingComplete": True,
        }),
        encoding="utf-8",
    )
    (seed / "antigravity-cli" / "settings.json").write_text(
        json.dumps({"theme": "dark", "trustedWorkspaces": ["/existing"]}),
        encoding="utf-8",
    )
    (seed / "antigravity-cli" / "history.jsonl").write_text("secret-history\n", encoding="utf-8")
    (seed / "antigravity-cli" / "conversation_summaries.db").write_bytes(b"summaries")
    (seed / "config" / "config.json").write_text('{"k":1}\n', encoding="utf-8")
    (seed / "config" / "mcp_config.json").write_text('{"mcp":true}\n', encoding="utf-8")

    image_home = tmp_path / "image-home"
    (image_home / ".config").mkdir(parents=True)
    (image_home / ".gemini").symlink_to(seed)
    (image_home / ".config" / "antigravity").symlink_to(seed / "antigravity-config")
    (image_home / ".gitconfig").write_text("[user]\n\tname = tester\n", encoding="utf-8")

    wolt = wolts / "pal"
    (wolt / "wolt").mkdir(parents=True)
    (wolt / "wolt" / "wolt.json").write_text('{"name":"pal"}\n', encoding="utf-8")

    bin_dir = tmp_path / "bin"
    _make_fake_agy(bin_dir)

    script = tmp_path / "wagy"
    script.write_text(
        WAGY.read_text(encoding="utf-8").replace("IMAGE_HOME=/home/node", f"IMAGE_HOME={image_home}"),
        encoding="utf-8",
    )
    script.chmod(0o755)

    return {
        "wolts": wolts,
        "seed": seed,
        "image_home": image_home,
        "wolt": wolt,
        "bin_dir": bin_dir,
        "script": script,
    }


def _run_wagy(env_paths: dict[str, Path], *, cwd: Path, extra_env: dict[str, str] | None = None, args: list[str] | None = None) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PATH"] = f"{env_paths['bin_dir']}:{env.get('PATH', '')}"
    env["HOME"] = str(env_paths["image_home"])
    env["WOLTSPACE_WOLTS_DIR"] = str(env_paths["wolts"])
    env.pop("WOLTSPACE_WOLT_HOME", None)
    env.pop("WOLTSPACE_ISOLATION", None)
    env.pop("GIT_CONFIG_GLOBAL", None)
    if extra_env:
        for k, v in extra_env.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
    return subprocess.run(
        [str(env_paths["script"]), *(args or [])],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _tree_hashes(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _make_sqlite_db(path: Path, value: str, *, wal: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        if wal:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("CREATE TABLE IF NOT EXISTS items (v TEXT)")
        conn.execute("INSERT INTO items VALUES (?)", (value,))
        conn.commit()
        if wal:
            # Leave WAL file on disk by not checkpointing before exit.
            conn.execute("INSERT INTO items VALUES (?)", (value + "-wal",))
            conn.commit()
    finally:
        if not wal:
            conn.close()
        else:
            # Close without truncating WAL if possible; verify -wal exists.
            conn.close()


# ---------------------------------------------------------------------------
# wagy tests
# ---------------------------------------------------------------------------

def test_wagy_sets_home_seeds_once_and_updates_trust(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    wolt = env_paths["wolt"]

    res = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
    assert res.returncode == 0, res.stderr
    assert f"HOME={wolt}" in res.stdout
    assert f"GIT_CONFIG_GLOBAL={env_paths['image_home'] / '.gitconfig'}" in res.stdout

    gemini = wolt / ".gemini"
    cli = gemini / "antigravity-cli"
    cfg = wolt / ".config" / "antigravity"
    assert gemini.is_dir() and not gemini.is_symlink()
    assert cli.is_dir() and not cli.is_symlink()
    assert cfg.is_dir() and not cfg.is_symlink()
    assert stat.S_IMODE(gemini.stat().st_mode) == 0o700
    assert stat.S_IMODE(cfg.stat().st_mode) == 0o700
    assert (gemini / ".gitignore").read_text(encoding="utf-8") == "*\n"
    assert (cfg / ".gitignore").read_text(encoding="utf-8") == "*\n"

    token = cli / "antigravity-oauth-token"
    assert token.read_text(encoding="utf-8") == "seed-token-1"
    assert stat.S_IMODE(token.stat().st_mode) == 0o600
    assert (gemini / "config" / "config.json").is_file()
    assert not (gemini / "config" / "mcp_config.json").exists()
    assert not (cli / "history.jsonl").exists()
    assert not (cli / "conversation_summaries.db").exists()

    settings = json.loads((cli / "settings.json").read_text(encoding="utf-8"))
    assert settings["theme"] == "dark"
    assert "/existing" in settings["trustedWorkspaces"]
    assert str(wolt.resolve()) in settings["trustedWorkspaces"]

    # Modify wolt token; second run must NOT overwrite it.
    token.write_text("refreshed-token", encoding="utf-8")
    res2 = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
    assert res2.returncode == 0
    assert token.read_text(encoding="utf-8") == "refreshed-token"


def test_wagy_replaces_legacy_gemini_symlink(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    wolt = env_paths["wolt"]
    before_hashes = _tree_hashes(env_paths["seed"])
    (wolt / ".gemini").symlink_to(env_paths["seed"])

    res = _run_wagy(env_paths, cwd=wolt)
    assert res.returncode == 0, res.stderr
    assert f"HOME={wolt.resolve()}" in res.stdout
    assert (wolt / ".gemini").is_dir() and not (wolt / ".gemini").is_symlink()
    assert (wolt / ".gemini" / "antigravity-cli").is_dir() and not (wolt / ".gemini" / "antigravity-cli").is_symlink()
    assert _tree_hashes(env_paths["seed"]) == before_hashes

    # Real dir with content stays intact on subsequent runs.
    marker = wolt / ".gemini" / "keep.txt"
    marker.write_text("keep", encoding="utf-8")
    res2 = _run_wagy(env_paths, cwd=wolt)
    assert res2.returncode == 0
    assert marker.read_text(encoding="utf-8") == "keep"


def test_wagy_replaces_legacy_config_antigravity_symlink(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    wolt = env_paths["wolt"]
    before_hashes = _tree_hashes(env_paths["seed"])
    (wolt / ".config").mkdir(parents=True)
    (wolt / ".config" / "antigravity").symlink_to(env_paths["seed"] / "antigravity-config")

    res = _run_wagy(env_paths, cwd=wolt)
    assert res.returncode == 0, res.stderr
    assert f"HOME={wolt.resolve()}" in res.stdout
    assert (wolt / ".config" / "antigravity").is_dir() and not (wolt / ".config" / "antigravity").is_symlink()
    assert _tree_hashes(env_paths["seed"]) == before_hashes


def test_wagy_refuses_symlinked_config_or_gemini_parent(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    wolt = env_paths["wolt"]
    image_home = env_paths["image_home"]
    shared_cfg_link = image_home / ".config" / "antigravity"
    other_dir = tmp_path / "other-dir"
    other_dir.mkdir()

    # Case 1: wolt/.config symlinked to fake image .config -> refuse, leave image link untouched.
    (wolt / ".config").symlink_to(image_home / ".config")
    res1 = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
    assert res1.returncode == 0
    assert f"HOME={image_home}" in res1.stdout
    assert "refusing per-wolt agy setup" in res1.stderr
    assert shared_cfg_link.is_symlink()
    assert shared_cfg_link.resolve() == (env_paths["seed"] / "antigravity-config").resolve()

    # Case 2: wolt/.gemini symlinked to some other folder (not shared seed) -> refuse, leave untouched.
    (wolt / ".config").unlink()
    (wolt / ".gemini").symlink_to(other_dir)
    res2 = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
    assert res2.returncode == 0
    assert f"HOME={image_home}" in res2.stdout
    assert "refusing per-wolt agy setup" in res2.stderr
    assert (wolt / ".gemini").is_symlink()
    assert (wolt / ".gemini").resolve() == other_dir.resolve()

    # Case 3: wolt/.config/antigravity symlinked to some other folder -> refuse, leave untouched.
    (wolt / ".gemini").unlink()
    (wolt / ".config").mkdir()
    (wolt / ".config" / "antigravity").symlink_to(other_dir)
    res3 = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
    assert res3.returncode == 0
    assert f"HOME={image_home}" in res3.stdout
    assert "refusing per-wolt agy setup" in res3.stderr
    assert (wolt / ".config" / "antigravity").is_symlink()
    assert (wolt / ".config" / "antigravity").resolve() == other_dir.resolve()


def test_wagy_pwd_guard_and_bare_login(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    wolts = env_paths["wolts"]
    apps_dir = wolts / "apps" / "demo"
    apps_dir.mkdir(parents=True)
    dot_dir = wolts / ".space"
    dot_dir.mkdir(parents=True)

    for non_wolt in (apps_dir, dot_dir, wolts, tmp_path):
        res = _run_wagy(env_paths, cwd=non_wolt)
        assert res.returncode == 0
        assert f"HOME={env_paths['image_home']}" in res.stdout


def test_wagy_parallel_starts_leave_whole_token(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    wolt = env_paths["wolt"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [
            pool.submit(_run_wagy, env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
            for _ in range(4)
        ]
        results = [f.result() for f in futs]

    for r in results:
        assert r.returncode == 0, r.stderr
    token = wolt / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"
    assert token.read_text(encoding="utf-8") == "seed-token-1"
    assert stat.S_IMODE(token.stat().st_mode) == 0o600


def test_wagy_missing_seed_warns_and_launches(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    (env_paths["seed"] / "antigravity-cli" / "antigravity-oauth-token").unlink()
    wolt = env_paths["wolt"]

    res = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
    assert res.returncode == 0
    assert "antigravity-oauth-token" in res.stderr


def test_wagy_host_isolation_untouched(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    wolt = env_paths["wolt"]

    res = _run_wagy(
        env_paths,
        cwd=wolt,
        extra_env={"WOLTSPACE_ISOLATION": "host", "WOLTSPACE_WOLT_HOME": str(wolt)},
    )
    assert res.returncode == 0
    assert f"HOME={env_paths['image_home']}" in res.stdout
    assert not (wolt / ".gemini").exists()


def test_wagy_trust_only_wolt_home_not_pwd(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    wolt = env_paths["wolt"]
    wolts = env_paths["wolts"]
    dot_dir = wolts / ".gemini"
    other_wolt = wolts / "nunu"
    (other_wolt / "wolt").mkdir(parents=True)
    (other_wolt / "wolt" / "wolt.json").write_text('{"name":"nunu"}\n', encoding="utf-8")

    for cwd in (wolts, dot_dir, other_wolt):
        res = _run_wagy(env_paths, cwd=cwd, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
        assert res.returncode == 0, res.stderr

    settings = json.loads((wolt / ".gemini" / "antigravity-cli" / "settings.json").read_text(encoding="utf-8"))
    trusted = settings["trustedWorkspaces"]
    assert str(wolt.resolve()) in trusted
    assert str(wolts.resolve()) not in trusted
    assert str(dot_dir.resolve()) not in trusted
    assert str(other_wolt.resolve()) not in trusted


def test_wagy_refuses_invalid_wolt_home_and_preserves_shared_link(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    wolts = env_paths["wolts"]
    wolt = env_paths["wolt"]
    image_home = env_paths["image_home"]
    link_to_wolts = tmp_path / "link-to-wolts"
    link_to_wolts.symlink_to(wolts)
    dotdot_to_wolts = f"{wolt}/.."

    bad_homes = [
        str(image_home),
        str(wolts),
        dotdot_to_wolts,
        str(link_to_wolts),
    ]
    for bad in bad_homes:
        res = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": bad})
        assert res.returncode == 0, res.stderr
        assert f"HOME={image_home}" in res.stdout
        assert "--add-dir" not in res.stdout
        assert (image_home / ".gemini").is_symlink()
        assert (image_home / ".gemini").resolve() == env_paths["seed"].resolve()


def test_wagy_real_image_guard_and_pwd_via_symlink(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    wolts = env_paths["wolts"]
    wolt = env_paths["wolt"]

    # real_image check: even if image_home is inside wolts with wolt/wolt.json, it is refused.
    image_in_wolts = wolts / "img-node"
    (image_in_wolts / "wolt").mkdir(parents=True)
    (image_in_wolts / "wolt" / "wolt.json").write_text('{"name":"img-node"}\n', encoding="utf-8")
    (image_in_wolts / ".gemini").symlink_to(env_paths["seed"])
    img_script = tmp_path / "wagy-img"
    img_script.write_text(
        WAGY.read_text(encoding="utf-8").replace("IMAGE_HOME=/home/node", f"IMAGE_HOME={image_in_wolts}"),
        encoding="utf-8",
    )
    img_script.chmod(0o755)
    img_env_paths = {**env_paths, "image_home": image_in_wolts, "script": img_script}
    res_img = _run_wagy(img_env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(image_in_wolts)})
    assert res_img.returncode == 0, res_img.stderr
    assert f"HOME={image_in_wolts}" in res_img.stdout
    assert "--add-dir" not in res_img.stdout
    assert (image_in_wolts / ".gemini").is_symlink()

    # PWD reached through a symlink outside wolts resolves to the wolt home.
    pwd_link = tmp_path / "link-to-pal"
    pwd_link.symlink_to(wolt)
    res_link = _run_wagy(env_paths, cwd=pwd_link)
    assert res_link.returncode == 0, res_link.stderr
    assert f"HOME={wolt.resolve()}" in res_link.stdout


def test_wagy_reseeds_token_when_shared_is_newer(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    wolt = env_paths["wolt"]
    seed_tok = env_paths["seed"] / "antigravity-cli" / "antigravity-oauth-token"
    wolt_tok = wolt / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"

    # Copy missing -> seeded.
    res1 = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
    assert res1.returncode == 0, res1.stderr
    assert wolt_tok.read_text(encoding="utf-8") == "seed-token-1"
    assert stat.S_IMODE(wolt_tok.stat().st_mode) == 0o600

    # Wolt newer -> kept.
    wolt_tok.write_text("wolt-refreshed", encoding="utf-8")
    os.utime(seed_tok, (1_700_000_000, 1_700_000_000))
    os.utime(wolt_tok, (1_700_000_100, 1_700_000_100))
    res2 = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
    assert res2.returncode == 0, res2.stderr
    assert wolt_tok.read_text(encoding="utf-8") == "wolt-refreshed"

    # Shared newer -> replaced atomically with mode 600.
    seed_tok.write_text("re-signed-in-token", encoding="utf-8")
    os.utime(seed_tok, (1_700_000_200, 1_700_000_200))
    res3 = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
    assert res3.returncode == 0, res3.stderr
    assert wolt_tok.read_text(encoding="utf-8") == "re-signed-in-token"
    assert stat.S_IMODE(wolt_tok.stat().st_mode) == 0o600


def test_wagy_seeds_onboarding_once_and_never_overwrites(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    wolt = env_paths["wolt"]
    cache_dir = wolt / ".gemini" / "antigravity-cli" / "cache"
    onboarding = cache_dir / "onboarding.json"

    res1 = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
    assert res1.returncode == 0, res1.stderr
    assert cache_dir.is_dir() and stat.S_IMODE(cache_dir.stat().st_mode) == 0o700
    assert onboarding.is_file() and stat.S_IMODE(onboarding.stat().st_mode) == 0o600
    assert json.loads(onboarding.read_text(encoding="utf-8")) == {
        "onboardingComplete": True,
        "consumerOnboardingComplete": True,
        "enterpriseOnboardingComplete": True,
    }

    # Modify wolt's onboarding.json; second run must not overwrite it.
    onboarding.write_text('{"onboardingComplete": false}\n', encoding="utf-8")
    res2 = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
    assert res2.returncode == 0, res2.stderr
    assert json.loads(onboarding.read_text(encoding="utf-8")) == {"onboardingComplete": False}


def test_wagy_keeps_image_home_when_folder_prep_fails(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    wolt = env_paths["wolt"]
    # Regular file blocks mkdir -p for .gemini
    (wolt / ".gemini").write_text("blocker", encoding="utf-8")

    res = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
    assert res.returncode == 0
    assert f"HOME={env_paths['image_home']}" in res.stdout
    assert "failed to prepare per-wolt agy directories" in res.stderr


def test_wagy_cleans_stale_seed_files_on_start(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    wolt = env_paths["wolt"]
    cli = wolt / ".gemini" / "antigravity-cli"
    cli.mkdir(parents=True)
    stale = cli / ".seed.leftover"
    stale.write_text("partial-token", encoding="utf-8")
    os.utime(stale, (1_700_000_000, 1_700_000_000))
    fresh = cli / ".seed.inflight"
    fresh.write_text("in-flight", encoding="utf-8")

    res = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
    assert res.returncode == 0, res.stderr
    assert not stale.exists()
    assert fresh.exists()
    assert (cli / "antigravity-oauth-token").read_text(encoding="utf-8") == "seed-token-1"


def test_wagy_merges_shared_permissions_add_only(tmp_path: Path) -> None:
    env_paths = _setup_wagy_env(tmp_path)
    wolt = env_paths["wolt"]
    seed_settings = env_paths["seed"] / "antigravity-cli" / "settings.json"
    wolt_settings = wolt / ".gemini" / "antigravity-cli" / "settings.json"

    # First run seeds settings.json
    assert _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)}).returncode == 0
    assert not (wolt / ".gemini" / "config" / "mcp_config.json").exists()

    # Customize wolt's settings.json
    wdata = json.loads(wolt_settings.read_text(encoding="utf-8"))
    wdata["customKey"] = "keep-me"
    wdata["permissions"] = {"deny": ["Bash(custom:*)"]}
    wolt_settings.write_text(json.dumps(wdata), encoding="utf-8")

    # Update shared settings.json with new permissions + different theme
    seed_settings.write_text(
        json.dumps({
            "theme": "light",
            "permissions": {
                "deny": ["Bash(rm -rf:*)", "Bash(custom:*)"],
                "ask": ["Write(/etc/*)"],
            },
        }),
        encoding="utf-8",
    )

    res = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
    assert res.returncode == 0, res.stderr
    merged = json.loads(wolt_settings.read_text(encoding="utf-8"))
    assert merged["theme"] == "dark"
    assert merged["customKey"] == "keep-me"
    assert merged["permissions"]["deny"] == ["Bash(custom:*)", "Bash(rm -rf:*)"]
    assert merged["permissions"]["ask"] == ["Write(/etc/*)"]

    # Removing from shared does not remove from wolt (add-only)
    seed_settings.write_text(json.dumps({"permissions": {"deny": []}}), encoding="utf-8")
    res2 = _run_wagy(env_paths, cwd=wolt, extra_env={"WOLTSPACE_WOLT_HOME": str(wolt)})
    assert res2.returncode == 0, res2.stderr
    after = json.loads(wolt_settings.read_text(encoding="utf-8"))
    assert after["permissions"]["deny"] == ["Bash(custom:*)", "Bash(rm -rf:*)"]


def test_migration_refuses_symlinked_config_or_non_legacy_gemini(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wolts = tmp_path / "wolts"
    seed = wolts / ".gemini"
    src_cli = seed / "antigravity-cli"
    (src_cli / "conversations").mkdir(parents=True)
    cid = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
    _make_sqlite_db(src_cli / "conversations" / f"{cid}.db", "x")

    pal = wolts / "pal"
    (pal / "wolt").mkdir(parents=True)
    (pal / "wolt" / "wolt.json").write_text('{"name":"pal"}\n', encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (pal / ".config").symlink_to(outside)

    _init_lodge_db(wolts, [("pal", "antigravity", cid)])
    res1 = agy_migrate.migrate_agy_homes(wolts, seed)
    out1 = capsys.readouterr().out
    assert res1 == {}
    assert "agy-migrate: pal error:" in out1
    assert not (outside / "antigravity").exists()

    (pal / ".config").unlink()
    (pal / ".gemini").symlink_to(outside)
    res2 = agy_migrate.migrate_agy_homes(wolts, seed)
    out2 = capsys.readouterr().out
    assert res2 == {}
    assert "agy-migrate: pal error:" in out2
    assert not (outside / "antigravity-cli").exists()

    # Non-legacy .config/antigravity symlink -> skipped with one log line.
    (pal / ".gemini").unlink()
    (pal / ".config").mkdir()
    (pal / ".config" / "antigravity").symlink_to(outside)
    res3 = agy_migrate.migrate_agy_homes(wolts, seed)
    out3 = capsys.readouterr().out
    assert res3 == {}
    assert "agy-migrate: pal error:" in out3
    assert (pal / ".config" / "antigravity").is_symlink()

    # Legacy .config/antigravity symlink to shared antigravity-config -> replaced by real dir, target untouched.
    shared_cfg = seed / "antigravity-config"
    shared_cfg.mkdir(parents=True, exist_ok=True)
    (shared_cfg / "keep.txt").write_text("shared", encoding="utf-8")
    (pal / ".config" / "antigravity").unlink()
    (pal / ".config" / "antigravity").symlink_to(shared_cfg)
    before_hashes = _tree_hashes(seed)
    res4 = agy_migrate.migrate_agy_homes(wolts, seed)
    assert res4 == {"pal": (1, 0)}
    assert (pal / ".config" / "antigravity").is_dir() and not (pal / ".config" / "antigravity").is_symlink()
    assert _tree_hashes(seed) == before_hashes


def test_migration_seeds_onboarding_once_and_never_overwrites(tmp_path: Path) -> None:
    wolts = tmp_path / "wolts"
    seed = wolts / ".gemini"
    src_cache = seed / "antigravity-cli" / "cache"
    src_cache.mkdir(parents=True)
    (src_cache / "onboarding.json").write_text(
        json.dumps({
            "onboardingComplete": True,
            "consumerOnboardingComplete": True,
            "enterpriseOnboardingComplete": True,
        }),
        encoding="utf-8",
    )

    pal = wolts / "pal"
    (pal / "wolt").mkdir(parents=True)
    (pal / "wolt" / "wolt.json").write_text('{"name":"pal"}\n', encoding="utf-8")

    agy_migrate.seed_wolt_agy_home(pal, seed)
    dst_cache = pal / ".gemini" / "antigravity-cli" / "cache"
    dst_onboarding = dst_cache / "onboarding.json"
    assert dst_cache.is_dir() and stat.S_IMODE(dst_cache.stat().st_mode) == 0o700
    assert dst_onboarding.is_file() and stat.S_IMODE(dst_onboarding.stat().st_mode) == 0o600
    assert json.loads(dst_onboarding.read_text(encoding="utf-8"))["onboardingComplete"] is True

    dst_onboarding.write_text('{"onboardingComplete": false}\n', encoding="utf-8")
    agy_migrate.seed_wolt_agy_home(pal, seed)
    assert json.loads(dst_onboarding.read_text(encoding="utf-8")) == {"onboardingComplete": False}


def test_migration_output_distinguishes_counts_and_unreadable_db(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Missing lodge.db prints one line.
    assert agy_migrate.migrate_agy_homes(tmp_path / "missing") == {}
    out = capsys.readouterr().out
    assert "lodge.db not found" in out

    # Unreadable lodge.db (corrupt) prints one line.
    bad_root = tmp_path / "corrupt"
    (bad_root / ".space").mkdir(parents=True)
    (bad_root / ".space" / "lodge.db").write_text("not a sqlite db", encoding="utf-8")
    assert agy_migrate.migrate_agy_homes(bad_root) == {}
    out2 = capsys.readouterr().out
    assert "lodge.db unreadable" in out2


# ---------------------------------------------------------------------------
# migration tests
# ---------------------------------------------------------------------------

def _init_lodge_db(wolts_dir: Path, rows: list[tuple[str, str, str]]) -> Path:
    db = wolts_dir / ".space" / "lodge.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db))
    conn.execute(
        "CREATE TABLE sessions (wolt TEXT, harness TEXT, harness_session_id TEXT)"
    )
    conn.executemany("INSERT INTO sessions VALUES (?, ?, ?)", rows)
    conn.commit()
    conn.close()
    return db


def test_migration_copies_verifies_skips_and_preserves_shared(tmp_path: Path) -> None:
    wolts = tmp_path / "wolts"
    seed = wolts / ".gemini"
    src_cli = seed / "antigravity-cli"
    (src_cli / "conversations").mkdir(parents=True)
    (src_cli / "brain").mkdir(parents=True)
    (src_cli / "annotations").mkdir(parents=True)
    (src_cli / "antigravity-oauth-token").write_text("seed-tok", encoding="utf-8")

    pal = wolts / "pal"
    (pal / "wolt").mkdir(parents=True)
    (pal / "wolt" / "wolt.json").write_text('{"name":"pal"}\n', encoding="utf-8")

    nunu = wolts / "nunu"
    (nunu / "wolt").mkdir(parents=True)
    (nunu / "wolt" / "wolt.json").write_text('{"name":"nunu"}\n', encoding="utf-8")

    cid_owned = "11111111-1111-1111-1111-111111111111"
    cid_shared = "22222222-2222-2222-2222-222222222222"
    cid_unowned = "33333333-3333-3333-3333-333333333333"
    cid_bad = "../escape"

    _make_sqlite_db(src_cli / "conversations" / f"{cid_owned}.db", "hello")
    (src_cli / "brain" / cid_owned).mkdir(parents=True)
    (src_cli / "brain" / cid_owned / "note.md").write_text("brain-note", encoding="utf-8")
    (src_cli / "annotations" / f"{cid_owned}.json").write_text('{"a":1}', encoding="utf-8")

    _make_sqlite_db(src_cli / "conversations" / f"{cid_shared}.db", "two-owners")
    _make_sqlite_db(src_cli / "conversations" / f"{cid_unowned}.db", "no-owner")

    _init_lodge_db(
        wolts,
        [
            ("pal", "antigravity", cid_owned),
            ("pal", "antigravity", cid_shared),
            ("nunu", "antigravity", cid_shared),
            ("pal", "antigravity", cid_bad),
            ("missing-wolt", "antigravity", "44444444-4444-4444-4444-444444444444"),
        ],
    )

    before_hashes = _tree_hashes(seed)
    res1 = agy_migrate.migrate_agy_homes(wolts, seed)
    after_hashes = _tree_hashes(seed)

    assert before_hashes == after_hashes
    assert res1 == {"pal": (1, 0)}

    dst_cli = pal / ".gemini" / "antigravity-cli"
    assert (dst_cli / "conversations" / f"{cid_owned}.db").is_file()
    assert (dst_cli / "brain" / cid_owned / "note.md").read_text(encoding="utf-8") == "brain-note"
    assert (dst_cli / "annotations" / f"{cid_owned}.json").read_text(encoding="utf-8") == '{"a":1}'
    assert not (dst_cli / "conversations" / f"{cid_shared}.db").exists()
    assert not (dst_cli / "conversations" / f"{cid_unowned}.db").exists()
    assert stat.S_IMODE((dst_cli / "antigravity-oauth-token").stat().st_mode) == 0o600
    assert (pal / ".gemini" / ".gitignore").read_text(encoding="utf-8") == "*\n"

    # Running a second time does nothing new.
    res2 = agy_migrate.migrate_agy_homes(wolts, seed)
    assert res2 == {"pal": (0, 1)}


def test_migration_folds_wal_companions_in_staging(tmp_path: Path) -> None:
    wolts = tmp_path / "wolts"
    seed = wolts / ".gemini"
    src_cli = seed / "antigravity-cli"
    (src_cli / "conversations").mkdir(parents=True)

    pal = wolts / "pal"
    (pal / "wolt").mkdir(parents=True)
    (pal / "wolt" / "wolt.json").write_text('{"name":"pal"}\n', encoding="utf-8")

    cid = "55555555-5555-5555-5555-555555555555"
    db_path = src_cli / "conversations" / f"{cid}.db"
    # Create a real WAL-mode db and keep a live connection open while copying its WAL bytes
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("CREATE TABLE items (v TEXT)")
    conn.execute("INSERT INTO items VALUES ('base')")
    conn.commit()
    conn.execute("INSERT INTO items VALUES ('from-wal')")
    conn.commit()
    # Snapshot the WAL + SHM while open, then close and restore them to simulate a crash-left WAL
    wal_bytes = Path(f"{db_path}-wal").read_bytes()
    shm_bytes = Path(f"{db_path}-shm").read_bytes()
    base_bytes = db_path.read_bytes()
    conn.close()
    db_path.write_bytes(base_bytes)
    Path(f"{db_path}-wal").write_bytes(wal_bytes)
    Path(f"{db_path}-shm").write_bytes(shm_bytes)

    _init_lodge_db(wolts, [("pal", "antigravity", cid)])
    before_hashes = _tree_hashes(seed)

    res = agy_migrate.migrate_agy_homes(wolts, seed)
    assert res == {"pal": (1, 0)}
    assert _tree_hashes(seed) == before_hashes

    dst_conv = pal / ".gemini" / "antigravity-cli" / "conversations"
    assert (dst_conv / f"{cid}.db").is_file()
    assert not (dst_conv / f"{cid}.db-wal").exists()
    assert not (dst_conv / f"{cid}.db-shm").exists()

    check_conn = sqlite3.connect(str(dst_conv / f"{cid}.db"))
    rows = [r[0] for r in check_conn.execute("SELECT v FROM items ORDER BY v").fetchall()]
    check_conn.close()
    assert rows == ["base", "from-wal"]


def test_migration_recovers_leftover_staging_and_never_overwrites(tmp_path: Path) -> None:
    wolts = tmp_path / "wolts"
    seed = wolts / ".gemini"
    src_cli = seed / "antigravity-cli"
    (src_cli / "conversations").mkdir(parents=True)

    pal = wolts / "pal"
    (pal / "wolt").mkdir(parents=True)
    (pal / "wolt" / "wolt.json").write_text('{"name":"pal"}\n', encoding="utf-8")

    cid = "66666666-6666-6666-6666-666666666666"
    _make_sqlite_db(src_cli / "conversations" / f"{cid}.db", "ok")
    (src_cli / "brain" / cid).mkdir(parents=True)
    (src_cli / "brain" / cid / "a.md").write_text("from-shared", encoding="utf-8")

    # Simulate leftover staging from a killed boot + an existing brain file that must not be overwritten.
    dst_cli = pal / ".gemini" / "antigravity-cli"
    (dst_cli / ".woltspace-migrate" / cid).mkdir(parents=True)
    (dst_cli / ".woltspace-migrate" / cid / "junk").write_text("half", encoding="utf-8")
    (dst_cli / "brain" / cid).mkdir(parents=True)
    (dst_cli / "brain" / cid / "a.md").write_text("existing-keep", encoding="utf-8")

    _init_lodge_db(wolts, [("pal", "antigravity", cid)])
    res = agy_migrate.migrate_agy_homes(wolts, seed)
    assert res == {"pal": (1, 0)}
    assert not (dst_cli / ".woltspace-migrate").exists()
    assert (dst_cli / "conversations" / f"{cid}.db").is_file()
    assert (dst_cli / "brain" / cid / "a.md").read_text(encoding="utf-8") == "existing-keep"


def test_migration_handles_missing_db_and_hash_mismatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Missing lodge.db -> returns empty, no error.
    assert agy_migrate.migrate_agy_homes(tmp_path / "empty-wolts") == {}

    wolts = tmp_path / "wolts"
    seed = wolts / ".gemini"
    src_cli = seed / "antigravity-cli"
    (src_cli / "conversations").mkdir(parents=True)
    pal = wolts / "pal"
    (pal / "wolt").mkdir(parents=True)
    (pal / "wolt" / "wolt.json").write_text('{"name":"pal"}\n', encoding="utf-8")

    cid = "77777777-7777-7777-7777-777777777777"
    _make_sqlite_db(src_cli / "conversations" / f"{cid}.db", "x")
    _init_lodge_db(wolts, [("pal", "antigravity", cid)])

    monkeypatch.setattr(agy_migrate, "_copy_and_verify_file", lambda s, d: False)
    res = agy_migrate.migrate_agy_homes(wolts, seed)
    assert res == {"pal": (0, 1)}
    assert not (pal / ".gemini" / "antigravity-cli" / "conversations" / f"{cid}.db").exists()


def test_migration_replaces_old_gemini_symlink_and_preserves_shared(tmp_path: Path) -> None:
    wolts = tmp_path / "wolts"
    seed = wolts / ".gemini"
    src_cli = seed / "antigravity-cli"
    (src_cli / "conversations").mkdir(parents=True)
    (src_cli / "antigravity-oauth-token").write_text("seed-tok", encoding="utf-8")

    pal = wolts / "pal"
    (pal / "wolt").mkdir(parents=True)
    (pal / "wolt" / "wolt.json").write_text('{"name":"pal"}\n', encoding="utf-8")
    (pal / ".gemini").symlink_to(seed)

    cid = "99999999-9999-9999-9999-999999999999"
    _make_sqlite_db(src_cli / "conversations" / f"{cid}.db", "symlink-case")
    _init_lodge_db(wolts, [("pal", "antigravity", cid)])

    before_hashes = _tree_hashes(seed)
    res = agy_migrate.migrate_agy_homes(wolts, seed)
    assert res == {"pal": (1, 0)}
    assert _tree_hashes(seed) == before_hashes
    assert (pal / ".gemini").is_dir() and not (pal / ".gemini").is_symlink()
    assert (pal / ".gemini" / "antigravity-cli" / "conversations" / f"{cid}.db").is_file()


def test_migration_exception_does_not_abort_and_entrypoint_hooks_migrate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Exception inside _read_owned_conversations must be caught, never raised.
    def _boom(_db: Path):
        raise RuntimeError("boom")

    monkeypatch.setattr(agy_migrate, "_read_owned_conversations", _boom)
    assert agy_migrate.migrate_agy_homes(tmp_path) == {}

    # Verify container_entrypoint.run_node_phase invokes migrate_agy_homes right after ensure_engine_homes.
    entrypoint_src = (REPO_ROOT / "src" / "woltspace" / "container_entrypoint.py").read_text(encoding="utf-8")
    idx_homes = entrypoint_src.index("ensure_engine_homes(wolts_dir, os.environ)")
    idx_mig = entrypoint_src.index("migrate_agy_homes(wolts_dir)", idx_homes)
    idx_tmux = entrypoint_src.index("open_tmux_window(", idx_mig)
    assert idx_homes < idx_mig < idx_tmux


# ---------------------------------------------------------------------------
# backup, outbox, and session_archive tests
# ---------------------------------------------------------------------------

def test_backup_and_outbox_skip_per_wolt_agy_credentials() -> None:
    paths = [
        ("pal/.gemini/antigravity-cli/antigravity-oauth-token", "antigravity-auth"),
        ("pal/.gemini/antigravity-cli/.seed.abc123", "antigravity-auth"),
        ("pal/.gemini/antigravity-config/credential-user-scope", "antigravity-credential"),
        ("pal/.config/antigravity/credential-user-scope", "antigravity-credential"),
    ]
    for rel, expected in paths:
        assert backup.secret_rule(rel) == expected
        assert outbox.credential_rule(Path("/workspace/wolts") / rel) == expected

    assert ".gemini/antigravity-cli/brain/" in backup.SLIM_CONTEXT_PREFIXES
    assert ".gemini/antigravity-cli/brain/" in backup.SLIM_TRANSCRIPT_PREFIXES


def test_session_archive_same_id_in_shared_and_wolt(tmp_path: Path) -> None:
    import lodge_db
    from harnesses import HARNESSES

    wolts = tmp_path / "wolts"
    home = tmp_path / "home"
    pal = wolts / "pal"
    (pal / "wolt").mkdir(parents=True)
    (pal / "wolt" / "wolt.json").write_text('{"name":"pal"}\n', encoding="utf-8")
    (wolts / "woltspace.json").write_text(json.dumps({"sessions": {"archive": True}}), encoding="utf-8")
    cid = "88888888-8888-8888-8888-888888888888"

    _make_sqlite_db(home / ".gemini" / "antigravity-cli" / "conversations" / f"{cid}.db", "shared")
    _make_sqlite_db(pal / ".gemini" / "antigravity-cli" / "conversations" / f"{cid}.db", "wolt")
    with lodge_db.write(wolts) as conn:
        record = {
            "name": "pal-sess-1", "wolt": "pal", "status": "stopped",
            "harness": "antigravity", "harness_session_id": cid,
        }
        conn.execute(
            "INSERT OR REPLACE INTO sessions"
            " (name, wolt, status, created_at, harness, harness_session_id, record, updated_at)"
            " VALUES (?, ?, ?, 1, ?, ?, ?, 1)",
            ("pal-sess-1", "pal", "stopped", "antigravity", cid, json.dumps(record)),
        )

    report = session_archive.refresh(wolts, HARNESSES, home=home)
    stored_keys = [line.split(" -> ")[0] for line in report.stored]
    assert f"home:.gemini/antigravity-cli/conversations/{cid}.db" in stored_keys
    assert f"root:pal/.gemini/antigravity-cli/conversations/{cid}.db" in stored_keys
    assert report.skipped == []
