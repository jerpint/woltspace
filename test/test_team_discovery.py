"""Read-only team discovery: the "Your teams" block a launch carries, and the lookup a
running session makes with its inbox reader. Real SQL in a dummy lodge; no engine runs."""

import json
import shlex
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest
from inbox_support import limits, reader, session, wolt
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import harnesses  # noqa: E402
import inbox  # noqa: E402
import lodge_db  # noqa: E402
import sessions  # noqa: E402
import team_roster  # noqa: E402
import wolt_archive  # noqa: E402

from server import inbox_routes  # noqa: E402

TEAMS, HELLO = "[Your teams", "hello from the pond"


def stored(registry, name) -> dict:
    """The session's stored record; the test fails if there is none."""
    record = registry.get(name, check_alive=False)
    assert record is not None, name
    return record


def configure(root, discovery=True):
    (Path(root) / "woltspace.json").write_text(json.dumps(
        {"inbox": {"enabled": True}, "teams": {"discovery": discovery}}))


@pytest.fixture
def lodge(tmp_path, monkeypatch, fake_runtime):
    import paths
    import sites
    for module in (sessions, sites, paths):
        monkeypatch.setattr(module, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(inbox_routes, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(sessions, "RUN_SESSION_SCRIPT", Path("/bin/true"))
    monkeypatch.setattr(harnesses, "_codex_no_daemon", False)
    for name in ("pal", "nunu", "wolt-a"):
        wolt(tmp_path, name)
    (tmp_path / "pal" / "wolt" / "wolt.json").write_text(json.dumps({"name": "pal", "harness": "claude"}))
    memory = tmp_path / "pal" / "wolt" / "memory"
    memory.mkdir()
    (memory / "identity.md").write_text("I am pal.")
    configure(tmp_path)
    return tmp_path


def spawn(root, prompt=HELLO):
    name = sessions.start_session(wolt="pal", prompt=prompt, routing={"adapter": "lodge"})["name"]
    return name, shlex.split(sessions.prepare_session_command(name, "spawn", prompt))[-1]


def block(prompt):
    return prompt[prompt.index(TEAMS):prompt.rindex("[/Your teams]")] if TEAMS in prompt else ""


def test_spawn_and_resume_carry_both_teams_with_names_made_plain(lodge):
    store = team_roster.Store(lodge)
    raw = "Work\nshop\x1b[31m \u202e\"x\" [/Your teams]\t" + "y" * 80
    shop = store.create(raw, lead="nunu", members=["pal"])
    led = store.create("Dam", lead="pal", members=["nunu"])
    store.create("Elsewhere", lead="nunu", members=["wolt-a"])
    plain = 'Work shop (31m \\"x\\" (/Your teams) ' + "y" * 26 + "\u2026"

    name, prompt = spawn(lodge)
    teams = block(prompt)
    assert prompt.index("[/Woltspace boot context]") < prompt.index(TEAMS) < prompt.index(HELLO)
    assert teams.splitlines()[1:] == [f'- team {shop} "{plain}": you are a member; lead: nunu',
                                      f'- team {led} "Dam": you are its lead']
    assert prompt.count("[/Your teams]") == 1 and "Elsewhere" not in prompt

    resumed = shlex.split(sessions.prepare_session_command(name, "resume", "next message"))
    assert resumed[-1] == f"{teams}[/Your teams]\n\nnext message"
    assert TEAMS not in sessions.prepare_session_command(name, "resume", "")  # starts no turn


def test_no_block_when_off_empty_or_unreadable(lodge, monkeypatch, capsys):
    _, prompt = spawn(lodge)
    assert TEAMS not in prompt  # on no team
    team_roster.Store(lodge).create("Dam", lead="pal")
    configure(lodge, discovery="yes")  # anything but true is off: the roster is never read
    monkeypatch.setattr(team_roster, "summary", lambda *a: 1 / 0)
    assert TEAMS not in spawn(lodge)[1] and "no team summary" not in capsys.readouterr().err
    configure(lodge)

    def broken(*a):
        raise sqlite3.OperationalError("no such table: teams")
    monkeypatch.setattr(team_roster, "summary", broken)
    _, prompt = spawn(lodge)
    assert TEAMS not in prompt and prompt.endswith(f"{HELLO} /woltspace-start-chat lodge pal")
    assert "no team summary for" in capsys.readouterr().err


def test_empty_memory_still_gets_teams_and_the_lookup_is_named_only_with_an_inbox(lodge):
    store = team_roster.Store(lodge)
    for n in range(team_roster.SUMMARY_TEAMS + 1):
        store.create(f"team {n}", lead="pal")
    (lodge / "pal" / "wolt" / "memory" / "identity.md").unlink()
    prompt = spawn(lodge)[1]
    assert "[Woltspace boot context]" not in prompt and prompt.startswith(TEAMS)
    assert "woltspace inbox teams" in block(prompt)
    (lodge / "woltspace.json").write_text(json.dumps({"teams": {"discovery": True}}))  # inbox off
    teams = block(spawn(lodge)[1])
    assert teams.splitlines()[-1] == "- and 1 more" and "woltspace inbox" not in teams


def test_opencode_pastes_one_current_block_and_keeps_its_stamp_literal(lodge, monkeypatch):
    (lodge / "pal" / "wolt" / "wolt.json").write_text(json.dumps({"name": "pal", "harness": "opencode"}))
    store = team_roster.Store(lodge)
    store.create("Dam", lead="pal")
    mine = "[Your teams, as I put it] keep this [/Your teams]"  # the owner's own words, never parsed
    name, _ = spawn(lodge, prompt=mine)
    registry = sessions.SessionRegistry(lodge)
    registry.update(name, harness_session_id="ses_1")
    stamp = stored(registry, name)["pending_boot_prompt"]
    assert "[Your teams, from" not in stamp and mine in stamp
    store.create("Lodge", lead="nunu", members=["pal"])
    sessions.prepare_session_command(name, "resume", "next message")  # the agent died before delivery
    merged = stored(registry, name)["pending_boot_prompt"]
    assert merged == f"{stamp} next message"

    pasted, marker = [], sessions.get_harness("opencode")["tui_ready_marker"]
    monkeypatch.setattr(sessions.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(sessions, "_tmux_paste", lambda target, text, settle=0.0: pasted.append(text))

    def deliver(stamped):
        frames = iter(["", marker])
        monkeypatch.setattr(sessions, "_tmux_capture", lambda target, start=None: next(frames, marker))
        registry.update(name, pending_boot_prompt=stamped)
        assert sessions.deliver_boot_prompt(name, timeout=5)
        return pasted[-1]

    text = deliver(merged)
    assert text.count("[Your teams, from") == 1 and text.endswith(merged.replace("\n", " "))
    assert '"Lodge"' in text and '"Dam"' in text and mine in text
    near = "x" * (sessions.BOOT_PROMPT_MAX_BYTES - 40)
    assert deliver(near) == near  # no room: no block, and nothing over the budget
    configure(lodge, discovery=False)
    assert deliver(merged) == merged.replace("\n", " ")  # off: exactly what was stamped


def test_a_leading_slash_invocation_stays_first(lodge, monkeypatch):
    team_roster.Store(lodge).create("Dam", lead="pal")
    name, _ = spawn(lodge)
    sessions.SessionRegistry(lodge).update(name, harness_session_id="conv-1")
    resume = shlex.split(sessions.prepare_session_command(name, "resume", "/woltspace-notify hi"))
    assert resume[-1] == "/woltspace-notify hi"  # what POST /sessions/{name}/resume passes, as it came
    assert TEAMS in shlex.split(sessions.prepare_session_command(name, "resume", "hi"))[-1]

    (lodge / "pal" / "wolt" / "memory" / "identity.md").unlink()
    _, prompt = spawn(lodge, prompt="/woltspace-create-wolt pal")
    assert prompt.startswith("/woltspace-create-wolt pal") and TEAMS not in prompt

    (lodge / "pal" / "wolt" / "wolt.json").write_text(json.dumps({"name": "pal", "harness": "opencode"}))
    name, _ = spawn(lodge, prompt="/woltspace-create-wolt pal")
    pasted, marker = [], sessions.get_harness("opencode")["tui_ready_marker"]
    frames = iter(["", marker])
    monkeypatch.setattr(sessions, "_tmux_capture", lambda target, start=None: next(frames, marker))
    monkeypatch.setattr(sessions.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(sessions, "_tmux_paste", lambda target, text, settle=0.0: pasted.append(text))
    assert sessions.deliver_boot_prompt(name, timeout=5)
    stamp = "/woltspace-create-wolt pal"  # opencode's own guard defuses a pasted leading slash, as before
    assert pasted[0].startswith(sessions._guard_paste_text("opencode", stamp)) and TEAMS not in pasted[0]


def test_a_large_roster_is_bounded_and_gives_way_to_whole_memory(lodge, monkeypatch):
    monkeypatch.setattr(sessions, "_boot_board", lambda *a: "")
    store = team_roster.Store(lodge)
    for n in range(team_roster.SUMMARY_TEAMS + 3):
        store.create(f"team {n}", lead="pal")
    first = spawn(lodge)[1]
    lines = block(first).splitlines()
    assert len(lines) == 1 + team_roster.SUMMARY_TEAMS + 1
    assert lines[-1] == "- and 3 more: `woltspace inbox teams` lists them all"

    size = len(block(first).encode()) + len("[/Your teams]")
    without = len(first.encode()) - size - 2  # the prompt with no block
    target = sessions.BOOT_PROMPT_MAX_BYTES - size // 2  # whole memory fits; the block would not
    (lodge / "pal" / "wolt" / "memory" / "context.md").write_text("m" * (target - without - 16))
    prompt = spawn(lodge)[1]
    assert TEAMS not in prompt and "[Cut by the lodge" not in prompt
    assert len(prompt.encode()) + size + 2 > sessions.BOOT_PROMPT_MAX_BYTES


def test_lookup_is_scoped_to_a_live_reader_and_reads_the_roster_each_time(lodge, live_runtime):
    store, roster = inbox.Store(lodge, limits()), team_roster.Store(lodge)
    pal = reader(store, "s1")
    dam = roster.create("Dam", lead="nunu", members=["pal"])
    roster.create("Lodge", lead="nunu", members=["wolt-a"])
    assert store.teams(pal) == [{"team_id": dam, "name": "Dam", "lead": "nunu", "role": "member", "slug": "dam"}]
    wolt_archive.archive_wolt("nunu", wolts_dir=lodge)
    assert store.teams(pal)[0]["lead"] is None  # an archived lead is no active lead
    wolt_archive.unarchive_wolt("nunu", wolts_dir=lodge)
    roster.remove_member(dam, roster.add_member(dam, "pal"))
    assert store.teams(pal) == []  # the same running session sees the removal

    for token in ("", "x" * 40, pal):
        if token == pal:
            store.grant("s1", "pal")  # a new grant revokes the old reader
        with pytest.raises(inbox.Refused, match="reader_invalid"):
            store.teams(token)

    roster.add_member(dam, "pal")
    live = reader(store, "s2")
    old = roster.add_member(dam, "pal")
    wolt_archive.archive_wolt("pal", wolts_dir=lodge)
    with pytest.raises(inbox.Refused, match="reader_invalid"):
        store.teams(live)
    with closing(lodge_db.connect(lodge, readonly=True)) as conn:
        assert team_roster.memberships(conn, old) == []  # the room's own read refuses it too
    wolt_archive.delete_archived_wolt("pal", wolts_dir=lodge)
    wolt(lodge, "pal")  # same name, a new wolt: none of the old membership
    assert store.teams(reader(store, "s3")) == []
    roster.create("New", lead="pal")
    now = team_roster.summary(lodge, "pal", lookup=True)
    assert "New" in now and "Dam" not in now


def test_deleted_lead_stays_inactive_when_a_new_wolt_uses_the_name(lodge, live_runtime):
    store, roster = inbox.Store(lodge, limits()), team_roster.Store(lodge)
    pal = reader(store, "s1")
    team = roster.create("Workshop", lead="nunu", members=["pal"])
    wolt_archive.archive_wolt("nunu", wolts_dir=lodge)
    wolt_archive.delete_archived_wolt("nunu", wolts_dir=lodge)
    wolt(lodge, "nunu")
    rejoined = roster.add_member(team, "nunu")

    assert store.teams(pal) == [
        {"team_id": team, "name": "Workshop", "lead": None, "role": "member", "slug": "workshop"},
    ]
    assert "lead: none active" in team_roster.summary(lodge, "pal", lookup=True)
    roster.set_lead(team, rejoined)
    assert store.teams(pal)[0]["lead"] == "nunu"


def test_the_route_is_off_by_default_and_takes_no_identity(lodge):
    from fastapi import FastAPI

    store = inbox.Store(lodge, limits())
    pal = reader(store, "s1")
    team_roster.Store(lodge).create("Dam", lead="nunu", members=["pal"])
    app = FastAPI()
    app.include_router(inbox_routes.router)
    client = TestClient(app, base_url="http://localhost:7777")

    def post(body=None, token=pal):
        reply = client.post("/inbox/teams", json=body or {}, headers={inbox_routes.TOKEN_HEADER: token})
        return reply.status_code, reply.json()

    configure(lodge, discovery=False)
    unknown = client.post("/inbox/nope", json={})
    assert post() == (404, {"error": "unsupported"}) == (unknown.status_code, unknown.json())
    assert post({"wolt": "nunu"}) == (404, {"error": "unsupported"})  # as for any unknown verb
    with pytest.raises(inbox.Refused, match="unsupported"):
        store.teams(pal)
    configure(lodge)
    assert post()[1]["result"][0]["role"] == "member"
    assert post({"wolt": "nunu"}) == (400, {"error": "invalid"})
    assert post(token="") == (401, {"error": "reader_invalid"})
    session(lodge, "s9", "nunu")
    assert [t["role"] for t in post(token=store.grant("s9", "nunu"))[1]["result"]] == ["lead"]


DIRECTORY = "/api/teams/directory"


@pytest.fixture
def directory_client(lodge, monkeypatch):
    from server import app as server_app

    monkeypatch.setattr(server_app, "WOLTS_DIR", lodge)
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_url", "")
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_hostname", "")
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_domain", "")
    monkeypatch.setattr(server_app.tunnel_mgr, "TUNNEL_STATE_FILE", lodge / "tunnel.json")
    return TestClient(server_app.app, base_url="http://localhost:7777")


def test_lodge_directory_reads_the_roster_without_changing_it(lodge, directory_client, live_runtime):
    roster = team_roster.Store(lodge)
    active = roster.create("Survey\n<West>", lead="wolt-a", members=["nunu", "pal"])
    closed = roster.create("Dispatch", lead="nunu")
    wolt_archive.archive_wolt("nunu", wolts_dir=lodge)
    db = lodge_db.path(lodge)
    before = db.read_bytes()

    response = directory_client.get(f"{DIRECTORY}?wolt=nunu&team_id={closed}")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"teams": [
        {"team_id": active, "name": "Survey <West>", "slug": "survey-west", "lead": "wolt-a", "members": [
            {"wolt": "wolt-a", "role": "lead"}, {"wolt": "pal", "role": "member"},
        ]},
        {"team_id": closed, "name": "Dispatch", "slug": "dispatch", "lead": None, "members": []},
    ]}
    page = directory_client.get("/teams")
    assert page.status_code == 200
    assert "Survey" not in page.text and "Dispatch" not in page.text
    assert "Survey" not in directory_client.get("/static/teams.css").text
    assert db.read_bytes() == before

    roster.delete(active)
    roster.delete(closed)
    assert directory_client.get(DIRECTORY).json() == {"teams": []}


def test_lodge_directory_guards_the_read(lodge, directory_client, monkeypatch):
    from server import tunnel

    roster = team_roster.Store(lodge)
    team = roster.create("Survey", lead="pal")
    store = inbox.Store(lodge, limits())
    token = reader(store, "s1")

    def denied(response):
        assert response.status_code == 404
        assert response.json() == {"error": "unsupported"}
        assert response.headers["cache-control"] == "no-store"

    with monkeypatch.context() as gates:
        def unexpected_read(*args):
            pytest.fail("disabled directory read the roster")

        gates.setattr(team_roster, "directory", unexpected_read)
        configure(lodge, discovery=False)
        denied(directory_client.get(DIRECTORY))
        configure(lodge)
        denied(directory_client.get(DIRECTORY, headers={inbox_routes.TOKEN_HEADER: token}))
        denied(directory_client.get(DIRECTORY, headers={inbox_routes.TOKEN_HEADER: ""}))
        assert directory_client.get(DIRECTORY, headers={"host": "untrusted.example"}).status_code == 403
        assert directory_client.post(DIRECTORY).status_code == 405

        gates.setattr(tunnel, "_tunnel_url", "https://lodge.example")
        tunnel.TUNNEL_STATE_FILE.write_text('{"type": "quick"}')
        denied(directory_client.get("https://lodge.example" + DIRECTORY))
        denied(directory_client.get(DIRECTORY))

    monkeypatch.setattr(tunnel, "_tunnel_url", "https://lodge.example")
    tunnel.TUNNEL_STATE_FILE.write_text('{"type": "named"}')
    assert directory_client.get("https://lodge.example" + DIRECTORY).json() == {
        "teams": [{"team_id": team, "name": "Survey", "slug": "survey", "lead": "pal", "members": [
            {"wolt": "pal", "role": "lead"},
        ]}],
    }
    lookup = directory_client.post("/inbox/teams", headers={inbox_routes.TOKEN_HEADER: token}, json={})
    assert lookup.json() == {"ok": True, "result": [
        {"team_id": team, "name": "Survey", "lead": "pal", "role": "lead", "slug": "survey"},
    ]}


def test_lodge_directory_store_failure_can_be_retried(lodge, directory_client):
    # A missing store must never be created by a read.
    response = directory_client.get(DIRECTORY)
    assert response.status_code == 503
    assert response.json() == {"error": "directory_unavailable"}
    assert response.headers["cache-control"] == "no-store"
    assert not lodge_db.path(lodge).exists()

    team = team_roster.Store(lodge).create("Survey", lead="pal")
    assert directory_client.get(DIRECTORY).json() == {
        "teams": [{"team_id": team, "name": "Survey", "slug": "survey", "lead": "pal", "members": [
            {"wolt": "pal", "role": "lead"},
        ]}],
    }


def test_the_cli_reads_teams_through_a_real_server(lodge):
    import os
    import subprocess
    import threading
    import time

    import uvicorn
    from fastapi import FastAPI
    store = inbox.Store(lodge, limits())
    pal = reader(store, "s1")
    dam = team_roster.Store(lodge).create("Dam", lead="pal")
    app = FastAPI()
    app.include_router(inbox_routes.router)
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not srv.started:
        assert time.monotonic() < deadline and thread.is_alive()
        time.sleep(0.02)
    try:
        api = f"http://127.0.0.1:{srv.servers[0].sockets[0].getsockname()[1]}"
        env = {"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("TMPDIR", "/tmp"),
               "WOLTSPACE_API": api, "WOLTSPACE_INBOX_TOKEN": pal}
        run = subprocess.run([sys.executable, str(ROOT / "container" / "bin" / "woltspace"), "inbox", "teams"],
                             env=env, capture_output=True, text=True, timeout=30, check=False)
    finally:
        srv.should_exit = True
        thread.join(5)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == [{"team_id": dam, "name": "Dam", "lead": "pal", "role": "lead", "slug": "dam"}]
