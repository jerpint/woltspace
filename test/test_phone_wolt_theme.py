"""GET /api/wolt/theme: what a wolt wrote in wolt/lodge-theme.txt comes back checked, and only for a known wolt."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "phone_connector_theme_mod", ROOT / "container" / "connectors" / "phone" / "phone_connector.py")
connector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(connector)


def lodge(monkeypatch, tmp_path, text=None):
    monkeypatch.setattr(connector, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(connector, "DIST", ROOT / "lodge" / "public")
    monkeypatch.setattr(connector, "known_wolt", lambda name: name == "nell")
    if text is not None:
        folder = tmp_path / "nell" / "wolt"
        folder.mkdir(parents=True)
        (folder / "lodge-theme.txt").write_text(text, encoding="utf-8")


def test_only_checked_values_come_out(monkeypatch, tmp_path):
    lodge(monkeypatch, tmp_path, "color-acc: #1f6f8b\nrobert'); drop table chats;--\ncolor-paper: url(x)\n")
    code, out = connector.wolt_theme("nell")
    assert code == 200
    assert out["vars"] == {"--color-acc": "#1f6f8b"}
    assert [d["line"] for d in out["dropped"]] == [2, 3]
    assert "drop table" not in str(out)


def test_no_file_is_the_default_look(monkeypatch, tmp_path):
    lodge(monkeypatch, tmp_path)
    code, out = connector.wolt_theme("nell")
    assert code == 200 and out["vars"] == {}


def test_a_wolt_that_is_not_yours_is_not_read(monkeypatch, tmp_path):
    lodge(monkeypatch, tmp_path, "color-acc: #1f6f8b\n")
    for name in ("someone", "../nell", ""):
        assert connector.wolt_theme(name)[0] == 404
