"""Host permission defaults and exact-target Auto grants."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "container" / "lib"))

from execution_policy import (
    AutoGrantStore,
    ExecutionPolicy,
    POLICY_VERSION,
    RECORD_VERSION,
    resolve_execution_policy,
)
from session_targets import SessionTarget


def _target(tmp_path, wolt="testwolt", repo="repo"):
    wolts = tmp_path / "wolts"
    (wolts / wolt).mkdir(parents=True, exist_ok=True)
    workdir = tmp_path / repo
    workdir.mkdir(exist_ok=True)
    return SessionTarget.resolve(wolt, workdir, wolts_dir=wolts), wolts


def test_external_isolation_defaults_to_bypass(tmp_path):
    target, wolts = _target(tmp_path)
    policy, grant = resolve_execution_policy(
        None, isolation="external", target=target, grants=AutoGrantStore(wolts)
    )
    assert policy == ExecutionPolicy(mode="bypass", isolation="external")
    assert grant is None


def test_host_defaults_to_prompt_without_a_grant(tmp_path):
    target, wolts = _target(tmp_path)
    policy, grant = resolve_execution_policy(
        None, isolation="host", target=target, grants=AutoGrantStore(wolts)
    )
    assert policy == ExecutionPolicy(mode="prompt", isolation="host")
    assert grant is None


def test_host_defaults_to_bypass_where_the_grant_already_says_so(tmp_path):
    """The grant *is* the consent, so it decides the default too.

    Nothing on the spawn path asks for Auto by name — not the bot, not the
    lodge — so a host default of prompt regardless of the grant meant every
    unattended native session sat waiting for a human who was not there.
    """
    target, wolts = _target(tmp_path)
    store = AutoGrantStore(wolts)
    store.grant(target)

    policy, grant = resolve_execution_policy(
        None, isolation="host", target=target, grants=store
    )
    assert policy == ExecutionPolicy(mode="bypass", isolation="host")
    assert grant is not None
    assert grant.canonical_workdir == target.canonical_workdir


def test_a_grant_elsewhere_does_not_relax_this_target(tmp_path):
    """The default is decided by the exact pair, like the enforcement is."""
    granted, wolts = _target(tmp_path, repo="repo-a")
    other, _ = _target(tmp_path, repo="repo-b")
    store = AutoGrantStore(wolts)
    store.grant(granted)

    policy, grant = resolve_execution_policy(
        None, isolation="host", target=other, grants=store
    )
    assert policy.mode == "prompt"
    assert grant is None


def test_explicit_prompt_is_honored_even_where_auto_is_approved(tmp_path):
    """Asking to be asked always wins; the record says what actually ran."""
    target, wolts = _target(tmp_path)
    store = AutoGrantStore(wolts)
    store.grant(target)

    policy, grant = resolve_execution_policy(
        "prompt", isolation="host", target=target, grants=store
    )
    assert policy == ExecutionPolicy(mode="prompt", isolation="host")
    assert grant is None


def test_external_isolation_ignores_grants_entirely(tmp_path):
    """A container's default was never the host's, and still is not."""
    target, wolts = _target(tmp_path)
    store = AutoGrantStore(wolts)

    policy, grant = resolve_execution_policy(
        None, isolation="external", target=target, grants=store
    )
    assert policy == ExecutionPolicy(mode="bypass", isolation="external")
    assert grant is None

    store.grant(target)
    policy, grant = resolve_execution_policy(
        None, isolation="external", target=target, grants=store
    )
    assert policy == ExecutionPolicy(mode="bypass", isolation="external")
    assert grant is None


@pytest.mark.parametrize("mode", ["auto", "bypass"])
def test_one_host_grant_allows_auto_and_bypass_for_the_exact_wolt_and_path(tmp_path, mode):
    target_a, wolts = _target(tmp_path, repo="repo-a")
    target_b, _ = _target(tmp_path, repo="repo-b")
    store = AutoGrantStore(wolts)
    store.grant(target_a)

    policy, grant = resolve_execution_policy(
        mode, isolation="host", target=target_a, grants=store
    )
    assert policy == ExecutionPolicy(mode=mode, isolation="host")
    assert grant is not None

    with pytest.raises(PermissionError, match="Auto and Bypass are not approved .*repo-b"):
        resolve_execution_policy(
            mode, isolation="host", target=target_b, grants=store
        )


# Version 1 decoding is checked against migration 6 on the same inputs (test_lodge_db).
@pytest.mark.parametrize("mode", ["prompt", "auto", "bypass"])
def test_a_version_2_policy_reads_as_written(mode):
    stored = {"mode": mode, "isolation": "host", "policy_version": 2}
    assert ExecutionPolicy.from_record(stored).to_record() == stored
    assert RECORD_VERSION == 2


def test_an_unknown_record_version_is_refused_not_guessed():
    with pytest.raises(ValueError, match="unknown execution policy version: 3"):
        ExecutionPolicy.from_record({"mode": "auto", "isolation": "host", "policy_version": 3})


def test_the_grant_keeps_its_own_version():
    assert POLICY_VERSION == 1


def test_grant_for_same_path_does_not_cross_wolts(tmp_path):
    target_a, wolts = _target(tmp_path, wolt="alpha")
    target_b, _ = _target(tmp_path, wolt="beta")
    store = AutoGrantStore(wolts)
    store.grant(target_a)
    assert store.find(target_a) is not None
    assert store.find(target_b) is None


def test_grant_store_is_versioned_and_revocable(tmp_path):
    target, wolts = _target(tmp_path)
    store = AutoGrantStore(wolts)
    grant = store.grant(target)

    assert store.find(target).policy_version == POLICY_VERSION
    assert grant.approved_at > 0
    assert store.revoke(target) is True
    assert store.find(target) is None
    assert store.revoke(target) is False


def test_start_session_native_policy_and_grant_are_persisted(
    tmp_path, monkeypatch, fake_runtime
):
    import paths
    import sessions

    wolts = tmp_path / "wolts"
    home = wolts / "testwolt"
    (home / "wolt" / "site").mkdir(parents=True)
    (home / "wolt" / "wolt.json").write_text(
        json.dumps({"name": "testwolt", "type": "raccoon"})
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setattr(sessions, "WOLTS_DIR", wolts)
    monkeypatch.setattr(paths, "WOLTS_DIR", wolts)
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "host")

    default = sessions.start_session(wolt="testwolt", workdir=repo)
    assert default["execution_policy"]["mode"] == "prompt"
    default_cmd = sessions.prepare_session_command(default["name"], "spawn")
    assert "--dangerously-skip-permissions" not in default_cmd

    target = SessionTarget.resolve("testwolt", repo, wolts_dir=wolts)
    AutoGrantStore(wolts).grant(target)
    automated = sessions.start_session(
        wolt="testwolt", workdir=repo, execution_policy="auto"
    )
    assert automated["execution_policy"]["mode"] == "auto"
    assert automated["auto_grant"]["canonical_workdir"] == str(repo.resolve())
    auto_cmd = sessions.prepare_session_command(automated["name"], "spawn")
    assert "--permission-mode auto" in auto_cmd
    assert "--dangerously-skip-permissions" not in auto_cmd

    # And the caller that asks for nothing — every real spawn path — gets
    # Bypass, as before, because the grant is already there to say so.
    implicit = sessions.start_session(wolt="testwolt", workdir=repo)
    assert implicit["execution_policy"]["mode"] == "bypass"
    assert implicit["auto_grant"]["canonical_workdir"] == str(repo.resolve())
    assert "--dangerously-skip-permissions" in sessions.prepare_session_command(
        implicit["name"], "spawn"
    )


def _host_wolt(tmp_path, monkeypatch):
    import paths
    import sessions

    wolts = tmp_path / "wolts"
    home = wolts / "testwolt"
    (home / "wolt" / "site").mkdir(parents=True)
    (home / "wolt" / "wolt.json").write_text(
        json.dumps({"name": "testwolt", "type": "raccoon", "harness": "claude"})
    )
    monkeypatch.setattr(sessions, "WOLTS_DIR", wolts)
    monkeypatch.setattr(paths, "WOLTS_DIR", wolts)
    return wolts


def test_an_old_session_file_imported_after_the_migration_resumes_as_bypass(
    tmp_path, monkeypatch, fake_runtime
):
    import lodge_db
    import sessions

    wolts = _host_wolt(tmp_path, monkeypatch)
    lodge_db.connect(wolts).close()  # migration 6 has run; the file arrives after it
    folder = wolts / "testwolt" / ".state" / "sessions"
    folder.mkdir(parents=True)
    (folder / "testwolt-old.json").write_text(json.dumps({
        "name": "testwolt-old", "wolt": "testwolt", "harness": "claude",
        "status": "stopped", "created_at": 1,
        "harness_session_id": "00000000-0000-4000-8000-000000000001",
        "execution_policy": {"mode": "auto", "isolation": "external", "policy_version": 1},
    }))
    lodge_db.run_imports(wolts, {"sessions": sessions.import_sessions})
    command = sessions.prepare_session_command("testwolt-old", "resume")
    assert "--dangerously-skip-permissions" in command
    assert "--resume 00000000-0000-4000-8000-000000000001" in command


@pytest.mark.parametrize("isolation,granted,lodge,want", [
    ("host", True, "auto", "auto"),        # the lodge's choice, where the grant allows it
    ("host", False, "auto", "auto"),       # a lodge default of Auto is itself the consent
    ("host", False, "bypass", "prompt"),   # Bypass still needs the wolt's grant
    ("external", False, "auto", "auto"),
    ("host", True, "prompt", "prompt"),    # Ask needs no grant
    ("host", True, None, "bypass"),        # unset: nothing changes
    ("host", True, "nonsense", "bypass"),
])
def test_the_lodge_default_level_applies_only_where_allowed(isolation, granted, lodge, want):
    from execution_policy import default_mode
    assert default_mode(isolation, granted, lodge) == want


def test_a_lodge_default_of_auto_needs_no_grant_but_bypass_still_does(tmp_path):
    """The owner writing "auto" as the lodge default consents for every wolt;
    Bypass skips every check, so it stays behind the per-wolt grant."""
    target, wolts = _target(tmp_path)
    store = AutoGrantStore(wolts)
    for requested in (None, "auto"):
        policy, grant = resolve_execution_policy(
            requested, isolation="host", target=target, grants=store, lodge_default="auto")
        assert policy == ExecutionPolicy(mode="auto", isolation="host")
        assert grant is None
    with pytest.raises(PermissionError, match="not approved"):
        resolve_execution_policy(
            "bypass", isolation="host", target=target, grants=store, lodge_default="auto")
    with pytest.raises(PermissionError, match="not approved"):
        resolve_execution_policy("auto", isolation="host", target=target, grants=store)


def test_the_lodge_default_level_is_read_per_engine(tmp_path, monkeypatch):
    from harnesses import get_default_level
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    assert get_default_level("claude", "host") is None  # no woltspace.json
    (tmp_path / "woltspace.json").write_text(
        json.dumps({"sessions": {"default_execution_policy": "auto"}}))
    assert get_default_level("claude", "host") == "auto"
    assert get_default_level("codex", "host") == "auto"
    assert get_default_level("antigravity", "host") == "auto"
    assert get_default_level("antigravity", "external") is None
    assert get_default_level("codex", "external") is None  # Codex offers no Auto there
    assert get_default_level("pi", "host") is None
    (tmp_path / "woltspace.json").write_text(
        json.dumps({"sessions": {"default_execution_policy": []}}))
    assert get_default_level("claude", "host") is None  # malformed: ignored, not a crash


def test_a_spawn_that_asks_for_nothing_gets_the_lodge_default_level(
    tmp_path, monkeypatch, fake_runtime
):
    import sessions

    wolts = _host_wolt(tmp_path, monkeypatch)
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "host")
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(wolts))
    (wolts / "woltspace.json").write_text(
        json.dumps({"sessions": {"default_execution_policy": "auto"}}))
    repo = tmp_path / "repo"
    repo.mkdir()
    AutoGrantStore(wolts).grant(SessionTarget.resolve("testwolt", repo, wolts_dir=wolts))

    implicit = sessions.start_session(wolt="testwolt", workdir=repo)
    assert implicit["execution_policy"]["mode"] == "auto"
    explicit = sessions.start_session(wolt="testwolt", workdir=repo, execution_policy="bypass")
    assert explicit["execution_policy"]["mode"] == "bypass"


def test_a_lodge_default_of_auto_spawns_and_resumes_an_ungranted_wolt_in_auto(
    tmp_path, monkeypatch, fake_runtime
):
    """No grant anywhere: the lodge's Auto reaches the engine on spawn and on
    resume, the registry records no grant, and Bypass is still refused."""
    import sessions

    wolts = _host_wolt(tmp_path, monkeypatch)
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "host")
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(wolts))
    (wolts / "woltspace.json").write_text(
        json.dumps({"sessions": {"default_execution_policy": "auto"}}))
    repo = tmp_path / "repo"
    repo.mkdir()

    started = sessions.start_session(wolt="testwolt", workdir=repo)
    assert started["execution_policy"]["mode"] == "auto"
    assert started["auto_grant"] is None
    record = sessions.SessionRegistry().get(started["name"])
    assert record["execution_policy"]["mode"] == "auto" and record["auto_grant"] is None
    from harnesses import build_command
    for mode, extra in (("spawn", {}), ("resume", {"resume_id": "r1"})):
        command = build_command("claude", mode, execution_policy=record["execution_policy"], **extra)
        assert "--permission-mode auto" in command
    with pytest.raises(PermissionError, match="not approved"):
        sessions.start_session(wolt="testwolt", workdir=repo, execution_policy="bypass")


@pytest.mark.parametrize("configured,requested,resolved", [
    ("auto", None, "auto"),
    ("auto", "prompt", "prompt"),
    ("auto", "auto", "auto"),
    ("bypass", None, "prompt"),
    ("private-sentinel", None, "prompt"),
    ({"private-sentinel": []}, None, "prompt"),
])
def test_startup_diagnostics_only_contain_levels(
    tmp_path, monkeypatch, fake_runtime, caplog, capsys, configured, requested, resolved
):
    import sessions
    wolts = _host_wolt(tmp_path, monkeypatch)
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "host")
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(wolts))
    (wolts / "woltspace.json").write_text(json.dumps({
        "sessions": {"default_execution_policy": configured}}))
    started = sessions.start_session(wolt="testwolt", execution_policy=requested,
                                     prompt="private-sentinel")
    messages = [r.getMessage() for r in caplog.records if r.name == "harnesses"]
    assert messages == []
    assert capsys.readouterr().err == (
        f"Execution policy: requested={requested or 'none'} resolved={resolved}\n")
    record = sessions.SessionRegistry().get(started["name"])
    assert record is not None
    assert record["execution_policy"]["mode"] == resolved
    if resolved == "auto":
        from harnesses import build_command
        assert "--permission-mode auto" in build_command(
            "claude", "spawn", execution_policy=record["execution_policy"])


def test_unsupported_inherited_level_warning_is_allowlisted(tmp_path, monkeypatch, caplog):
    from harnesses import get_default_level
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    config = tmp_path / "woltspace.json"
    for raw in ("auto", "private-sentinel", {"private-sentinel": []}):
        config.write_text(json.dumps({"sessions": {"default_execution_policy": raw}}))
        caplog.clear()
        assert get_default_level("pi", "host", warn_unsupported=True) is None
        assert [r.getMessage() for r in caplog.records] == (
            ["Unsupported inherited execution policy: requested=auto"] if raw == "auto" else [])


def test_old_client_copying_capability_default_starts_in_auto(
    tmp_path, monkeypatch, fake_runtime
):
    import asyncio

    import sessions
    from harnesses import build_command

    from server import app as app_module
    wolts = _host_wolt(tmp_path, monkeypatch)
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "host")
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(wolts))
    (wolts / "woltspace.json").write_text(json.dumps({
        "sessions": {"default_execution_policy": "auto"}}))
    caps = asyncio.run(app_module.runtime_capabilities())
    started = sessions.start_session(
        wolt="testwolt", execution_policy=caps["default_execution_policy"])
    record = sessions.SessionRegistry().get(started["name"])
    assert record is not None
    assert record["execution_policy"]["mode"] == "auto"
    assert record["auto_grant"] is None
    assert "--permission-mode auto" in build_command(
        "claude", "spawn", execution_policy=record["execution_policy"])


def test_unsupported_default_warns_on_startup_after_validation(
    tmp_path, monkeypatch, fake_runtime, caplog, capsys
):
    import sessions
    wolts = _host_wolt(tmp_path, monkeypatch)
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "external")
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(wolts))
    (wolts / "woltspace.json").write_text(json.dumps({
        "sessions": {"default_execution_policy": "auto"}}))
    started = sessions.start_session(wolt="testwolt", harness="codex")
    assert started["execution_policy"]["mode"] == "bypass"
    assert [r.getMessage() for r in caplog.records if r.name == "harnesses"] == [
        "Unsupported inherited execution policy: requested=auto",
    ]
    assert capsys.readouterr().err == "Execution policy: requested=none resolved=bypass\n"


def test_antigravity_host_consent_lodge_default_and_revocation(
    tmp_path, monkeypatch, fake_runtime
):
    import shlex

    import harnesses
    import paths
    import sessions

    wolts = tmp_path / "wolts"
    home = wolts / "gravy"
    (home / "wolt" / "site").mkdir(parents=True)
    (home / "wolt" / "wolt.json").write_text(
        json.dumps({"name": "gravy", "type": "beaver", "harness": "antigravity"})
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setattr(sessions, "WOLTS_DIR", wolts)
    monkeypatch.setattr(paths, "WOLTS_DIR", wolts)
    monkeypatch.setattr(harnesses, "_engine_on_path", lambda binary: True)
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "host")
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(wolts))

    def _parse(cmd):
        args = shlex.split(cmd)
        return args, json.loads(args[args.index("--settings") + 1])

    # Without grant or lodge default: defaults to Ask; Auto and Bypass are refused.
    ask = sessions.start_session(wolt="gravy", workdir=repo)
    assert ask["execution_policy"]["mode"] == "prompt"
    ask_args, ask_settings = _parse(sessions.prepare_session_command(ask["name"], "spawn"))
    assert "--mode" not in ask_args and "--dangerously-skip-permissions" not in ask_args
    assert (ask_settings["agentMode"], ask_settings["toolPermission"]) == ("", "request-review")
    for blocked in ("auto", "bypass"):
        with pytest.raises(PermissionError, match="Auto and Bypass are not approved"):
            sessions.start_session(wolt="gravy", workdir=repo, execution_policy=blocked)

    # Lodge default Auto consents to Auto without a per-wolt grant; Bypass still refused.
    (wolts / "woltspace.json").write_text(
        json.dumps({"sessions": {"default_execution_policy": "auto"}})
    )
    lodge_auto = sessions.start_session(wolt="gravy", workdir=repo)
    assert lodge_auto["execution_policy"]["mode"] == "auto"
    assert lodge_auto["auto_grant"] is None
    auto_args, auto_settings = _parse(sessions.prepare_session_command(lodge_auto["name"], "spawn"))
    assert auto_args[auto_args.index("--mode") + 1] == "auto"
    assert auto_settings["agentMode"] == "auto"
    assert auto_settings["toolPermission"] == "request-review"
    assert auto_settings["enableTerminalSandbox"] is True
    with pytest.raises(PermissionError, match="Auto and Bypass are not approved"):
        sessions.start_session(wolt="gravy", workdir=repo, execution_policy="bypass")

    # Clear lodge default; exact-target host grant enables Auto and Bypass,
    # while explicit Ask still wins and revocation restores refusal.
    (wolts / "woltspace.json").unlink()
    store = AutoGrantStore(wolts)
    target = SessionTarget.resolve("gravy", repo, wolts_dir=wolts)
    store.grant(target)

    granted_auto = sessions.start_session(wolt="gravy", workdir=repo, execution_policy="auto")
    assert granted_auto["execution_policy"]["mode"] == "auto"
    assert granted_auto["auto_grant"]["canonical_workdir"] == str(repo.resolve())

    granted_bypass = sessions.start_session(wolt="gravy", workdir=repo, execution_policy="bypass")
    assert granted_bypass["execution_policy"]["mode"] == "bypass"
    bypass_args, bypass_settings = _parse(
        sessions.prepare_session_command(granted_bypass["name"], "spawn")
    )
    assert "--dangerously-skip-permissions" in bypass_args
    assert bypass_settings["agentMode"] == "accept-edits"
    assert bypass_settings["toolPermission"] == "always-proceed"
    assert bypass_settings["artifactReviewPolicy"] == "always-proceed"
    assert bypass_settings["enableTerminalSandbox"] is False

    explicit_ask = sessions.start_session(wolt="gravy", workdir=repo, execution_policy="prompt")
    assert explicit_ask["execution_policy"]["mode"] == "prompt"
    assert explicit_ask["auto_grant"] is None

    assert store.revoke(target) is True
    after_revoke = sessions.start_session(wolt="gravy", workdir=repo)
    assert after_revoke["execution_policy"]["mode"] == "prompt"
    for blocked in ("auto", "bypass"):
        with pytest.raises(PermissionError, match="Auto and Bypass are not approved"):
            sessions.start_session(wolt="gravy", workdir=repo, execution_policy=blocked)
