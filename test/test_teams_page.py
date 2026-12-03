from pathlib import Path
from unittest.mock import patch

from jinja2 import FileSystemLoader
from starlette.testclient import TestClient

from server import app as server_app


def test_teams_page_is_a_session_guide(tmp_path, monkeypatch):
    monkeypatch.setattr(server_app, "WOLTS_DIR", tmp_path)
    client = TestClient(server_app.app, base_url="http://localhost:7777")

    with patch("lodge_db.connect", side_effect=AssertionError("unexpected database read")):
        config = tmp_path / "woltspace.json"
        assert 'id="nav-teams"' not in client.get("/connectors").text
        config.write_text('{"teams":{"discovery":false}}')
        off_page = client.get("/teams")
        assert off_page.status_code == 200
        assert 'id="nav-teams"' not in off_page.text
        assert "Find your teams in a session" in off_page.text
        config.write_text('{"teams":{"discovery":true}}')
        assert 'id="nav-teams"' in client.get("/connectors").text
        page = client.get("/teams?wolt=finch")

    assert page.status_code == 200
    assert 'id="nav-teams" href="/teams" aria-current="page"' in page.text
    assert 'href="/?view=sessions">Open sessions' in page.text
    assert "finch" not in page.text
    assert "/inbox/teams" not in page.text
    assert client.post("/teams").status_code == 405
    assert client.get("/test/fixtures/teams_directory.html").status_code == 404


def test_private_membership_fixture():
    root = Path(__file__).resolve().parents[1]
    env = server_app.templates.env.overlay(loader=FileSystemLoader([
        root / "test" / "fixtures", root / "templates",
    ]))
    template = env.get_template("teams_directory.html")
    memberships = [
        {"team_id": 1, "name": "Survey <West>", "role": "lead", "lead": "lark"},
        {"team_id": 2, "name": "Field Notes", "role": "member", "lead": None},
    ]
    html = template.render(memberships=memberships)
    assert "Survey &lt;West&gt;" in html
    assert "Lead · lark" in html
    assert ">Member</span>" in html and ">Lead</span>" in html
    assert "No active team lead" in html
    assert "You’re on no teams." in template.render(memberships=[])
