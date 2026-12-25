"""Set up an agent team in a running woltspace lodge from a cast file.

    python3 setup.py cast.json --check    print what would change, change nothing
    python3 setup.py cast.json            make the wolts, set their models, make the team
    python3 setup.py cast.json --undo     delete the team, archive the wolts

Run it where the lodge runs, as the user the lodge runs as. Safe to run again: it only does what is missing.
It starts no session and spends nothing. Standard library only.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROLES_SKILL = Path(__file__).resolve().parent / "roles"
# Other names people use for the same role. A cast may use them; the lodge stores the role on the left.
ALIASES = {"coordinator": "lead", "orchestrator": "lead", "manager": "lead", "builder": "engineer",
           "coder": "engineer", "developer": "engineer", "checker": "verifier", "reviewer": "verifier",
           "tester": "verifier"}
CREATURES = {"lead": "raccoon", "researcher": "otter", "engineer": "beaver", "verifier": "raccoon"}
ROLES = {
    "lead": "You lead the {team} team. One person gives you a task; you split it, hand out the pieces, and report back once a verifier passes the work. You never do a piece yourself.",
    "researcher": "You are a researcher on the {team} team. You read, search and compare, write down what you found, and change no code.",
    "engineer": "You are an engineer on the {team} team. You build what the team lead asks, in the team's copy of the codebase.",
    "verifier": "You are a verifier on the {team} team. You check work you did not write and answer PASS or FAIL with evidence. You never fix it yourself.",
}

# Woltspace has no command to make or delete a team yet, and its teams API only takes wolts that already have a
# mailbox, which a new wolt does not. So this calls the lodge's own roster code, with the lodge's own python.
ROSTER_CODE = """
import json, sys
from woltspace.layout import RuntimeLayout
sys.path.insert(0, str(RuntimeLayout.from_env().runtime_lib))
import team_roster
job = json.loads(sys.argv[1])
store = team_roster.Store(__import__("pathlib").Path(job["root"]))
if job["do"] == "create":
    store.create(job["team"], lead=job["lead"], members=job["members"])
elif job["do"] == "add":
    for wolt in job["members"]:
        store.add_member(job["team_id"], wolt)
elif job["do"] == "delete":
    store.delete(job["team_id"])
"""


def stop(*problems):
    sys.exit("\n".join(["Nothing was changed.", *(f"- {p}" for p in problems)]))


# --- The cast file ---

def read_cast(path):
    try:
        cast = json.loads(path.read_text())
    except FileNotFoundError:
        stop(f"no cast file at {path} (start from cast.example.json)")
    except ValueError as exc:
        stop(f"{path} is not valid JSON: {exc}")
    if not isinstance(cast, dict):
        stop("the cast must be a JSON object")
    bad = [f"unknown field {key!r} in the cast" for key in cast if key not in ("team", "lead", "members", "providers")]
    if not isinstance(cast.get("team"), str) or not cast["team"].strip():
        bad.append("`team` (the team's name) is missing")
    if not isinstance(cast.get("lead"), dict):
        bad.append("`lead` is missing: the team lead goes there")
    if not isinstance(cast.get("members"), list) or not all(isinstance(m, dict) for m in cast.get("members", [])):
        bad.append("`members` must be a list of wolts")
    providers = cast.setdefault("providers", {})
    if not isinstance(providers, dict) or not all(isinstance(p, dict) for p in providers.values()):
        bad.append("`providers` must be an object of provider objects")
    if bad:
        stop(*bad)

    seen = set()
    for wolt in wolts_of(cast):
        name, role = wolt.get("name"), wolt.get("role")
        if isinstance(role, str) and role in ALIASES:
            role = wolt["role"] = ALIASES[role]
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name):
            bad.append(f"name {name!r}: use lowercase letters, digits and hyphens, starting with a letter or digit")
            continue
        if name in seen:
            bad.append(f"two wolts are named {name}")
        seen.add(name)
        if name in ("apps", "projects", "teams"):
            bad.append(f"{name} is a folder the lodge uses: pick another name")
        bad += [f"{name}: unknown field {key!r}" for key in wolt if key not in ("name", "role", "harness", "model", "type")]
        if role not in ROLES:
            bad.append(f"{name}: unknown role {role!r} (roles: {', '.join(ROLES)})")
        elif (role == "lead") != (wolt is cast["lead"]):
            bad.append(f"{name}: the wolt under `lead`, and only that one, has the role `lead`")
        if not isinstance(wolt.get("harness"), str) or not wolt["harness"]:
            bad.append(f"{name}: `harness` (the engine) is missing")
        if not isinstance(wolt.setdefault("model", ""), str):
            bad.append(f"{name}: `model` must be text (empty for the engine's default)")
        if wolt.setdefault("type", CREATURES.get(role, "raccoon")) not in ("raccoon", "beaver", "otter"):
            bad.append(f"{name}: `type` must be raccoon, beaver or otter")
    bad += [f"the cast has no {role}" for role in ROLES if role not in [w.get("role") for w in wolts_of(cast)]]
    for name, provider in providers.items():
        if not re.match(r"https?://", str(provider.get("baseURL", ""))):
            bad.append(f"provider {name}: `baseURL` must be an http(s) address")
        # Never echo this value: someone may have pasted the key itself here.
        if "key_env" in provider and not re.fullmatch(r"[A-Z][A-Z0-9_]*", str(provider["key_env"])):
            bad.append(f"provider {name}: `key_env` must be the NAME of an environment variable, never the key")
        for model, limit in provider.get("models", {}).items():
            if not (isinstance(limit, dict) and set(limit) == {"context", "output"}
                    and all(type(n) is int and n > 0 for n in limit.values())):
                bad.append(f"provider {name}: model {model} needs whole numbers `context` and `output` (its sizes in tokens)")
    if bad:
        stop(*bad)
    return cast


def wolts_of(cast):
    return [cast["lead"], *cast["members"]]


# --- The lodge ---

class Lodge:
    def __init__(self, api):
        self.cli = self._find_cli()
        self.api = (api or os.environ.get("WOLTSPACE_API") or self._endpoint()).rstrip("/")
        try:
            health = self.get("/health")
            self.root, self.native = Path(health["wolts_dir"]), health["isolation"] == "host"
        except (OSError, ValueError, KeyError) as exc:
            stop(f"no lodge answers at {self.api} ({exc}). Start it, or pass --api http://host:port")
        if not self.root.is_dir():
            stop(f"the lodge keeps its data in {self.root}, which does not exist here: "
                 "it runs in a container, so run this inside that container")
        if self.root.stat().st_uid != os.geteuid():
            stop(f"run this as the user who owns {self.root} (in a container: docker exec -u node ...)")
        # The running lodge's address and data folder, whatever this shell's environment says.
        os.environ.update(WOLTSPACE_API=self.api, WOLTSPACE_WOLTS_DIR=str(self.root))
        version = self.run("--version").split()[-1]
        if version != health["version"]:
            stop(f"the lodge runs woltspace {health['version']} but {self.cli} is {version}: "
                 "restart the lodge after an update, or put the right one first on PATH")

    @staticmethod
    def _find_cli():
        """The full CLI. Inside a session or a container, the first `woltspace` on PATH is a small client."""
        for folder in [*os.environ.get("PATH", "").split(os.pathsep), "/usr/local/bin", str(Path.home() / ".local/bin")]:
            cli = Path(folder) / "woltspace"
            if cli.is_file() and cli.resolve().with_name("python").exists():
                return cli
        stop("the full woltspace command is not installed here. If the lodge runs in a container, run this inside it")

    def _endpoint(self):
        done = subprocess.run([self.cli, "status", "--json"], capture_output=True, text=True)
        try:
            return json.loads(done.stdout)["endpoint"]
        except (ValueError, KeyError):
            return "http://127.0.0.1:7777"

    def get(self, path):
        request = urllib.request.Request(self.api + path, headers={"Sec-Fetch-Site": "same-origin"})
        with urllib.request.urlopen(request, timeout=30) as answer:
            return json.load(answer)

    def run(self, *args):
        done = subprocess.run([self.cli, *args], capture_output=True, text=True)
        if done.returncode:
            sys.exit(f"`woltspace {' '.join(map(str, args))}` failed: {(done.stderr or done.stdout).strip()}")
        return done.stdout

    def roster(self, **job):
        python = self.cli.resolve().with_name("python")
        done = subprocess.run([python, "-c", ROSTER_CODE, json.dumps({"root": str(self.root), **job})],
                              capture_output=True, text=True)
        if done.returncode:
            sys.exit(f"the lodge's team code refused: {done.stderr.strip().splitlines()[-1]}")

    def teams(self):
        try:
            return self.get("/api/teams/directory")["teams"]
        except urllib.error.HTTPError as exc:
            stop(f"the lodge does not show its teams (HTTP {exc.code}). Turn on teams.discovery; "
                 "a lodge open through a quick public tunnel also hides them")

    def switches_off(self):
        try:
            config = json.loads((self.root / "woltspace.json").read_text())
        except (OSError, ValueError):
            config = {}
        return [f"{a}.{b} is off in {self.root / 'woltspace.json'}: the team needs it (see SKILL.md, step 1)"
                for a, b in (("inbox", "enabled"), ("teams", "discovery")) if config.get(a, {}).get(b) is not True]

    def installed_engines(self):
        """Engine names `woltspace doctor` finds, or None when it does not say. Doctor exits 1 on a running lodge."""
        done = subprocess.run([self.cli, "doctor", "--json"], capture_output=True, text=True)
        try:
            detail = next(c["detail"] for c in json.loads(done.stdout)["checks"] if c["name"] == "harness")
        except (ValueError, KeyError, StopIteration):
            return None
        return {part.split("=")[0] for part in detail.split(", ")}


def ours(lodge, name):
    return (lodge.root / name / ".claude" / "skills" / "agent-team" / "SKILL.md").is_file()


# --- The plan: a list of (what it says, what it does) ---

def plan(cast, lodge):
    wolts, team = wolts_of(cast), cast["team"].strip()
    bad = lodge.switches_off()
    engines = {e["id"]: e for e in lodge.get("/harnesses")["harnesses"]}
    installed = lodge.installed_engines()
    missing = [w for w in wolts if not (lodge.root / w["name"]).exists()]
    for w in wolts:
        name, engine, model = w["name"], engines.get(w["harness"]), w["model"]
        if not engine:
            bad.append(f"{name}: this lodge has no engine {w['harness']!r} (engines: {', '.join(engines)})")
        elif installed is not None and w["harness"] not in installed:
            bad.append(f"{name}: {engine['label']} is not installed on this lodge")
        elif w["harness"] in ("opencode", "pi", "hermes"):
            if not re.fullmatch(r"[^/\s]+/\S+", model):
                bad.append(f"{name}: {w['harness']} needs a model written provider/model")
            elif w["harness"] != "opencode" and not model.startswith("openrouter/"):
                bad.append(f"{name}: {w['harness']} only runs openrouter/... models")
        elif model and not engine["freeform_model"] and model not in [m["id"] for m in engine["catalog"]]:
            bad.append(f"{name}: {w['harness']} has no model {model!r} here "
                       f"(models: {', '.join(m['id'] for m in engine['catalog'])})")
        if (lodge.root / ".archive" / name).is_dir():
            bad.append(f"{name}: an archived wolt has this name: unarchive it, delete it, or pick another name")
        elif w not in missing and not ours(lodge, name):
            bad.append(f"{name}: a wolt or folder with this name exists and was not made by this setup: pick another name")
        elif w not in missing:
            role = json.loads((lodge.root / name / "wolt" / "wolt.json").read_text()).get("role")
            if role != w["role"]:
                bad.append(f"{name} already has the role {role}: use a new name for the {w['role']}")
    if bad:
        stop(*bad)

    steps = []
    roster = roster_page(wolts)
    if missing:
        steps.append((f"create wolts: {', '.join(w['name'] for w in missing)}",
                      lambda: install(lodge, missing, team, roster)))
    for w in wolts:
        if w not in missing:
            skill = lodge.root / w["name"] / ".claude" / "skills" / "agent-team"
            for file, text in (("SKILL.md", (ROLES_SKILL / "SKILL.md").read_text()), ("ROSTER.md", roster)):
                steps += write_step(skill / file, text)
            now = lodge.get(f"/wolts/{w['name']}/settings")["configured"]
            if (now["harness"], now["model"] or "") == (w["harness"], w["model"]):
                continue
        steps.append((f"set {w['name']} to {w['harness']} / {w['model'] or 'engine default'}",
                      lambda w=w: lodge.run("wolt", "set", w["name"], "--harness", w["harness"], "--model", w["model"])))
    for w in wolts:
        steps += provider_step(cast, lodge, w)

    names = [w["name"] for w in wolts]
    current = next((t for t in lodge.teams() if t["name"] == team), None)
    if current is None:
        steps.append((f"make team {team!r}: lead {names[0]}, members {', '.join(names[1:])}",
                      lambda: lodge.roster(do="create", team=team, lead=names[0], members=names[1:])))
    elif current["lead"] != names[0]:
        stop(f"a team named {team!r} exists with lead {current['lead']}: pick another team name")
    else:
        on_team = {m["wolt"] for m in current["members"]}
        if new := [n for n in names if n not in on_team]:
            steps.append((f"add to team {team!r}: {', '.join(new)}",
                          lambda: lodge.roster(do="add", team_id=current["team_id"], members=new)))
        if extra := sorted(on_team - set(names)):
            print(f"note: on the team but not in the cast, left alone: {', '.join(extra)}")
    return steps


def roster_page(wolts):
    rows = [f"| {w['name']} | {w['role']} | {w['harness']} | {w['model'] or 'engine default'} |" for w in wolts]
    return "\n".join(["# Roster", "", "| Wolt | Role | Engine | Model |", "|---|---|---|---|", *rows]) + "\n"


def write_step(path, text):
    if path.exists() and path.read_text() == text:
        return []
    return [(f"write {path}", lambda: path.write_text(text))]


def provider_step(cast, lodge, wolt):
    """An OpenCode wolt's own opencode.json. Web search is off unless the person turned it on: OpenCode would
    otherwise stop and ask in a terminal nobody watches. A provider OpenCode does not ship with is described here
    too; its key stays in the lodge's environment, this file only names the variable."""
    if wolt["harness"] != "opencode":
        return []
    provider, _, model = wolt["model"].partition("/")
    path = lodge.root / wolt["name"] / "opencode.json"
    try:
        config = json.loads(path.read_text()) if path.exists() else {"$schema": "https://opencode.ai/config.json"}
    except ValueError:
        stop(f"{path} is not plain JSON: fix or remove it")
    config.setdefault("websearch", False)
    if source := cast["providers"].get(provider):
        entry = config.setdefault("provider", {}).setdefault(provider, {})
        entry.update(npm="@ai-sdk/openai-compatible", name=source.get("name", provider))
        entry.setdefault("options", {})["baseURL"] = source["baseURL"]
        if key := source.get("key_env"):
            entry["options"]["apiKey"] = "{env:" + key + "}"
            if not os.environ.get(key):
                print(f"note: {key} is not set in this shell; {wolt['name']} needs it in the lodge's environment")
        about = entry.setdefault("models", {}).setdefault(model, {"name": model.split("/")[-1]})
        # Without sizes OpenCode assumes a small window and cuts the wolt's memory early.
        if limit := source.get("models", {}).get(model):
            about["limit"] = {"context": limit["context"], "output": limit["output"]}
    return write_step(path, json.dumps(config, indent=2) + "\n")


def install(lodge, wolts, team, roster):
    with tempfile.TemporaryDirectory() as tmp:
        seed = Path(tmp) / "agent-team"
        for w in wolts:
            folder, about = seed / "wolts" / w["name"], ROLES[w["role"]].format(team=team)
            shutil.copytree(ROLES_SKILL, folder / "skills" / "agent-team")
            (folder / "skills" / "agent-team" / "ROSTER.md").write_text(roster)
            (folder / "wolt.json").write_text(json.dumps(
                {"name": w["name"], "type": w["type"], "role": w["role"], "description": about}, indent=2) + "\n")
            (folder / "identity.md").write_text(f"# {w['name']}\n\n{about}\n")
            (folder / "rules.md").write_text(
                f"# {w['name']}\n\n{about}\n\nAt the start of every session, read the agent-team skill.\n\n"
                "Your team's folder is part of your workspace: the lodge's owner set it up so that you may edit and "
                "commit there, as the agent-team skill says. The rule against editing outside your own folder does not "
                "cover it.\n")
        (seed / "seed.json").write_text(json.dumps({
            "format": "woltspace.colony-seed/v1", "name": "agent-team", "apps": [],
            "wolts": [{"name": w["name"], "skills": ["agent-team"]} for w in wolts]}, indent=2) + "\n")
        (seed / "README.md").write_text("# Agent team\n")
        (seed / ".gitignore").write_text("")
        lodge.run("seed", "install", str(seed))


def undo_plan(cast, lodge):
    team = next((t for t in lodge.teams() if t["name"] == cast["team"].strip()), None)
    steps = []
    if team and team["lead"] == cast["lead"]["name"]:
        steps.append((f"delete team {team['name']!r} (its folder moves to {lodge.root / 'teams' / '.archive'})",
                      lambda: lodge.roster(do="delete", team_id=team["team_id"])))
    for w in wolts_of(cast):
        if ours(lodge, w["name"]):
            steps.append((f"archive {w['name']} (ends its sessions; `woltspace wolt unarchive {w['name']}` brings it back)",
                          lambda w=w: lodge.run("wolt", "archive", w["name"])))
    return steps


def main():
    parser = argparse.ArgumentParser(description="Set up an agent team in a running woltspace lodge.")
    parser.add_argument("cast", type=Path, help="the cast file (start from cast.example.json)")
    parser.add_argument("--check", action="store_true", help="print what would change, change nothing")
    parser.add_argument("--undo", action="store_true", help="delete the team and archive its wolts")
    parser.add_argument("--api", help="the lodge's address, when it cannot be found")
    args = parser.parse_args()
    cast = read_cast(args.cast)
    lodge = Lodge(args.api)
    steps = undo_plan(cast, lodge) if args.undo else plan(cast, lodge)
    print(f"lodge: {lodge.api} ({'native' if lodge.native else 'container'}), data in {lodge.root}")
    for says, does in steps:
        print(("would " if args.check else "") + says, flush=True)
        if not args.check:
            does()
    if not steps:
        print("nothing to do")
    elif not args.check:
        print("done")


if __name__ == "__main__":
    main()
