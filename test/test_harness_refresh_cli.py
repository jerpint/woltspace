"""The control client reports refresh success and failures."""
import argparse
import runpy
from pathlib import Path

import pytest


def test_refresh_cli_calls_endpoint_and_reports_failures(monkeypatch, capsys):
    path = Path(__file__).resolve().parents[1] / "container/bin/woltspace"
    scope = runpy.run_path(str(path))
    command = scope["cmd_harness_refresh"]
    calls = []

    def request(method, path):
        calls.append((method, path))
        return 200, {"harness": "codex", "catalog": [{"id": "new"}]}

    monkeypatch.setitem(command.__globals__, "_req", request)
    command(argparse.Namespace(name="codex", json=False))
    assert calls == [("POST", "/harnesses/codex/refresh")]
    assert "models refreshed" in capsys.readouterr().out
    monkeypatch.setitem(command.__globals__, "_req", lambda *args: (502, {"error": "model refresh failed"}))
    with pytest.raises(SystemExit) as exc:
        command(argparse.Namespace(name="codex", json=True))
    assert exc.value.code == 1
    assert "model refresh failed" in capsys.readouterr().err
