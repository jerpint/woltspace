"""Each team's folder: made with the team, kept across renames, archived when it goes."""

import json

import pytest
import team_folders
import team_roster
from team_roster import Store


def _wolt(root, name):
    config = root / name / "wolt" / "wolt.json"
    config.parent.mkdir(parents=True)
    config.write_text("{}")


@pytest.fixture
def roster(tmp_path):
    root = tmp_path / "wolts"
    _wolt(root, "alpha")
    _wolt(root, "beta")
    return root, Store(root)


def _manifest(root, slug):
    return json.loads((root / "teams" / slug / "team.json").read_text())


@pytest.mark.parametrize("name, slug", [
    ("Survey", "survey"),
    ("Survey <West>", "survey-west"),
    ("  Équipe  Café!! ", "equipe-cafe"),
    ("🦫🦝", "team-7"),
    ("x" * 80, "x" * 40),
])
def test_slug_is_lowercase_ascii_words(name, slug):
    assert team_folders.slugify(name, 7) == slug


def test_a_new_team_gets_its_folder(roster):
    root, store = roster
    team = store.create("Survey West", lead="alpha", members=["beta"])

    folder = root / "teams" / "survey-west"
    assert _manifest(root, "survey-west")["team_id"] == team
    assert _manifest(root, "survey-west")["slug"] == "survey-west"
    assert (folder / "TEAM.md").read_text().startswith("# Survey West\n")
    assert (folder / "memory" / "context.md").is_file()
    assert (folder / "site").is_dir() and (folder / "files").is_dir()
    assert team_folders.slug_of(root, team) == "survey-west"


def test_settings_save_makes_the_folder_and_a_rename_keeps_it(roster):
    root, store = roster
    with team_roster.lodge_db.connect(root) as conn:
        ids = {w: team_roster.inbox.open_mailbox(conn, root, w) for w in ("alpha", "beta")}
    team = store.save(None, "Survey", ids["alpha"], [ids["alpha"], ids["beta"]])
    (root / "teams" / "survey" / "files" / "notes.md").write_text("kept")

    store.save(team, "Survey West", ids["beta"], [ids["alpha"], ids["beta"]])

    assert team_folders.index(root) == {team: "survey"}
    assert (root / "teams" / "survey" / "files" / "notes.md").read_text() == "kept"
    assert not (root / "teams" / "survey-west").exists()
    assert [t["slug"] for t in team_roster.directory(root)] == ["survey"]


def test_two_names_with_one_slug_get_two_folders(roster):
    root, store = roster
    first = store.create("Survey", lead="alpha")
    second = store.create("survey!", lead="beta")
    assert team_folders.index(root) == {first: "survey", second: "survey-2"}


def test_deleting_a_team_archives_its_folder(roster):
    root, store = roster
    team = store.create("Survey", lead="alpha")
    (root / "teams" / "survey" / "files" / "notes.md").write_text("kept")

    store.delete(team)

    assert not (root / "teams" / "survey").exists()
    archived = root / "teams" / ".archive" / f"survey-{team}"
    assert (archived / "files" / "notes.md").read_text() == "kept"
    assert team_folders.index(root) == {}
    again = store.create("Survey", lead="alpha")  # the slug is free again, the archive stays
    assert team_folders.index(root) == {again: "survey"} and archived.is_dir()


def test_reconcile_makes_missing_folders_and_archives_orphans(roster):
    root, store = roster
    team = store.create("Survey", lead="alpha")
    gone = root / "teams" / "survey"
    for path in sorted(gone.rglob("*"), reverse=True):
        path.rmdir() if path.is_dir() else path.unlink()
    gone.rmdir()
    orphan = root / "teams" / "old-crew"
    orphan.mkdir()
    (orphan / "team.json").write_text(json.dumps({"team_id": 999, "slug": "old-crew"}))
    stray = root / "teams" / "notes"  # not a team's folder: never touched
    stray.mkdir()
    (stray / "a.md").write_text("mine")

    assert team_folders.reconcile(root) == {"created": ["survey"], "archived": ["old-crew"]}
    assert team_folders.index(root) == {team: "survey"}
    assert (root / "teams" / ".archive" / "old-crew-999" / "team.json").is_file()
    assert (stray / "a.md").read_text() == "mine"
    assert team_folders.reconcile(root) == {"created": [], "archived": []}


def test_reconcile_without_a_roster_writes_nothing(tmp_path):
    root = tmp_path / "wolts"
    root.mkdir()
    assert team_folders.reconcile(root) == {"created": [], "archived": []}
    assert not (root / "teams").exists()


def test_a_wolt_named_teams_is_left_alone(roster):
    root, store = roster
    _wolt(root, "teams")
    team = store.create("Survey", lead="alpha")
    assert team_folders.slug_of(root, team) is None
    assert sorted(p.name for p in (root / "teams").iterdir()) == ["wolt"]
    assert team_folders.reconcile(root) == {"created": [], "archived": []}


def test_a_folder_failure_never_fails_the_roster_write(roster, monkeypatch):
    root, store = roster

    def broken(*args):
        raise OSError("disk full")
    monkeypatch.setattr(team_folders, "ensure", broken)
    team = store.create("Survey", lead="alpha")
    assert [t["team_id"] for t in team_roster.directory(root)] == [team]
    monkeypatch.undo()
    assert team_folders.reconcile(root)["created"] == ["survey"]
