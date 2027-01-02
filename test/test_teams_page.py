"""Regression checks that the retired Classic /teams page and assets stay gone."""

from pathlib import Path

from fastapi.testclient import TestClient

from server import app as lodge

ROOT = Path(__file__).resolve().parents[1]


def test_retired_classic_teams_page_is_gone():
    client = TestClient(lodge.app, base_url="http://localhost")
    assert client.get("/teams").status_code == 404
    assert not (ROOT / "templates" / "teams.html").exists()
    assert not (ROOT / "public" / "static" / "teams.js").exists()
