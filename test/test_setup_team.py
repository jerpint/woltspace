"""The setup-team skill's script: what it accepts as a cast, what it writes for an OpenCode wolt,
and that the lodge's team code it calls is still there."""
import importlib.util
import inspect
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from team_roster import Store

SKILL = Path(__file__).resolve().parent.parent / "container" / "skills" / "setup-team"
spec = importlib.util.spec_from_file_location("setup_team", SKILL / "setup.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


def cast(**changes):
    data = json.loads((SKILL / "cast.example.json").read_text())
    data.update(changes)
    return data


def read(tmp_path, data):
    path = tmp_path / "cast.json"
    path.write_text(json.dumps(data))
    return setup.read_cast(path)


def refused(tmp_path, data):
    with pytest.raises(SystemExit) as stopped:
        read(tmp_path, data)
    assert str(stopped.value).startswith("Nothing was changed.")
    return str(stopped.value)


def test_the_example_cast_is_accepted(tmp_path):
    wolts = setup.wolts_of(read(tmp_path, cast()))
    assert [w["role"] for w in wolts] == ["lead", "researcher", "engineer", "verifier"]


def test_other_names_for_a_role_are_accepted(tmp_path):
    data = cast()
    data["lead"]["role"] = "coordinator"
    data["members"][-1]["role"] = "checker"
    assert [w["role"] for w in setup.wolts_of(read(tmp_path, data))] == ["lead", "researcher", "engineer", "verifier"]


def test_a_second_engineer_is_accepted(tmp_path):
    data = cast()
    data["members"].append({"name": "anvil", "role": "engineer", "harness": "claude", "model": "sonnet"})
    assert "anvil" in [w["name"] for w in setup.wolts_of(read(tmp_path, data))]


@pytest.mark.parametrize("change, says", [
    (lambda c: c["members"].pop(), "no verifier"),
    (lambda c: c["members"][0].update(role="wizard"), "unknown role"),
    (lambda c: c["members"][0].update(name="Scout!"), "scout!"),
    (lambda c: c["members"][1].update(name=c["members"][0]["name"]), "scout"),
    (lambda c: c.update(surprise=1), "unknown field"),
])
def test_a_bad_cast_stops_before_anything_is_made(tmp_path, change, says):
    data = cast()
    change(data)
    assert says in refused(tmp_path, data).lower()


def test_a_key_pasted_where_its_name_belongs_is_not_shown(tmp_path):
    data = cast()
    data["providers"]["featherless"]["key_env"] = "sk-made-up-secret-123"
    assert "sk-made-up-secret-123" not in refused(tmp_path, data)


def test_an_opencode_wolt_gets_its_provider_sizes_and_no_web_search(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATHERLESS_API_KEY", "made-up")
    data = read(tmp_path, cast())
    scout = next(w for w in setup.wolts_of(data) if w["name"] == "scout")
    (tmp_path / "scout").mkdir()
    for _, do in setup.provider_step(data, SimpleNamespace(root=tmp_path), scout):
        do()
    config = json.loads((tmp_path / "scout" / "opencode.json").read_text())
    provider = config["provider"]["featherless"]
    assert config["websearch"] is False
    assert provider["options"] == {"baseURL": "https://api.featherless.ai/v1", "apiKey": "{env:FEATHERLESS_API_KEY}"}
    assert provider["models"]["Qwen/Qwen4-35B-A3B"]["limit"] == {"context": 1048576, "output": 32768}
    assert "made-up" not in json.dumps(config)
    assert setup.provider_step(data, SimpleNamespace(root=tmp_path), scout) == []  # a second run changes nothing


def test_a_wolt_on_another_engine_gets_no_opencode_file(tmp_path):
    data = read(tmp_path, cast())
    forge = next(w for w in setup.wolts_of(data) if w["name"] == "forge")
    assert setup.provider_step(data, SimpleNamespace(root=tmp_path), forge) == []


def test_the_team_code_the_script_calls_still_exists():
    """The lodge has no command to make a team, so the script calls its roster code. This fails when that changes."""
    assert list(inspect.signature(Store.create).parameters) == ["self", "name", "lead", "members"]
    assert list(inspect.signature(Store.add_member).parameters)[:3] == ["self", "team_id", "wolt"]
    assert list(inspect.signature(Store.delete).parameters)[:2] == ["self", "team_id"]
    assert all(f"store.{call}(" in setup.ROSTER_CODE for call in ("create", "add_member", "delete"))
