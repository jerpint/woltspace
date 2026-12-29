"""CI guard: a flag the registry lists is read only by the registry or a declared adapter.

A literal scan, with a module's own string constants resolved. It catches `os.environ.get("KEY")`, `os.getenv` (positional or
`key=`), `get_env`,
`environ["KEY"]`, `"KEY" in environ`, a woltspace.json section and leaf read
as literals in one file, and the launcher's `$KEY` / `grep '^KEY='` forms. It
does not catch a key built at runtime (f-strings, joins) or one held in a
constant defined elsewhere: those escape any literal scan, so review still
owns them. Writes (`environ["KEY"] = ...`, `setdefault`, a sed that sets a
line) and unrelated fields (dict keys, argparse names) are not reads.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import flag_registry as fr  # container/lib, on sys.path through conftest

ROOT = Path(__file__).resolve().parents[1]

# (file, function or shell directive, flag key): the runtime readers the
# registry mirrors, each pinned by a parity test in test_flag_registry.py.
ADAPTERS = {
    ("container/lib/apps.py", "<module>", "WOLTSPACE_SHARING_ENABLED"),
    ("container/lib/chat_mirror.py", "enabled", "chat_mirror.enabled"),
    ("container/lib/chat_mirror.py", "permissions", "chat_mirror.permissions"),
    ("container/lib/conversation_log.py", "enabled", "conversation_log.enabled"),
    ("container/lib/inbox.py", "enabled", "inbox.enabled"),
    ("container/lib/inbox.py", "native_hints", "inbox.native_hints"),
    ("container/lib/team_roster.py", "discovery_enabled", "teams.discovery"),
    ("server/app.py", "_teams_owner", "WOLTSPACE_TEAMS_OWNER_HOST"),
    ("server/teams_owner.py", "configured_host", "WOLTSPACE_TEAMS_OWNER_HOST"),
    ("server/tunnel.py", "start_tunnel", "WOLTSPACE_PUBLIC_TUNNEL"),
    ("src/woltspace/session_archive.py", "enabled", "sessions.archive"),
    ("src/woltspace/session_archive.py", "keep_days_notice", "sessions.archive"),
    # the one tunnel parser the supervisor, status and container report share (via KEY)
    ("src/woltspace/tunnel_flag.py", "file_value", "WOLTSPACE_PUBLIC_TUNNEL"),
    ("src/woltspace/tunnel_flag.py", "resolve", "WOLTSPACE_PUBLIC_TUNNEL"),
    ("woltspace", "_tunnel_enabled", "WOLTSPACE_PUBLIC_TUNNEL"),
    ("container/lib/harnesses.py", "configured_default_level", "sessions.default_execution_policy"),
    ("container/lib/session_expiry.py", "get_idle_timeout", "sessions.idle_timeout_seconds"),
    ("container/lib/site_shell.py", "shell_disabled_for_lodge", "WOLTSPACE_SITE_SHELL"),
    ("container/lib/site_shell.py", "lodge_chat_configured", "page_lodge_chat.enabled"),
    ("container/lib/site_shell.py", "lodge_chat_switched_off", "WOLTSPACE_PAGE_LODGE_CHAT"),
    ("server/app.py", "set_session_expiry_setting", "sessions.idle_timeout_seconds"),  # the request body's field
    # the Lodge app's settings screen: the field as the lodge's own route gives and takes it, never the file
    ("container/connectors/phone/phone_connector.py", "lodge_settings", "sessions.idle_timeout_seconds"),
    ("container/connectors/phone/phone_connector.py", "set_lodge_settings", "sessions.idle_timeout_seconds"),
    ("server/state.py", "install_starter_seed", "WOLTSPACE_STARTER_SEED"),
    ("src/woltspace/backup.py", "_encryption", "WOLTSPACE_BACKUP_AGE_RECIPIENT"),
    ("src/woltspace/channels.py", "plan", "DEV_MODE"),
    ("src/woltspace/container_entrypoint.py", "run_node_phase", "DEV_MODE"),
    ("src/woltspace/doctor.py", "_sharing_allowed", "WOLTSPACE_ALLOW_SHARED_DATA_ROOT"),
    # second readers of a connector switch, on the connector's own rule (flag_parse)
    ("server/app.py", "_telegram_configured", "ENABLE_TELEGRAM_BOT"),
    ("src/woltspace/whatsapp_setup.py", "configure", "ENABLE_WHATSAPP_AGENT"),
    # launcher and image build: reported as unknown, never mirrored
    ("woltspace", "_flag_bool", "WOLTSPACE_LOCAL"),  # top level, after the helper: the scan's label
    ("woltspace", "_check_node_sudo", "WOLTSPACE_NODE_SUDO"),
    ("woltspace", "_check_engines", "WOLTSPACE_ENGINES"),
    ("woltspace", "_setup_path", "WOLTSPACE_NONINTERACTIVE"),
    ("container/Dockerfile", "LABEL", "WOLTSPACE_NODE_SUDO"),
    ("container/Dockerfile", "RUN", "WOLTSPACE_NODE_SUDO"),
    ("container/Dockerfile", "RUN", "WOLTSPACE_CLAUDE_MANAGED_SETTINGS"),
    ("container/Dockerfile", "RUN", "WOLTSPACE_ENGINES"),
    ("container/Dockerfile", "LABEL", "WOLTSPACE_ENGINES"),
}
REGISTRY = "container/lib/flag_registry.py"
ENV_KEYS = {flag.env if flag.kind == "channel" else flag.key for flag in fr.FLAGS
            if flag.kind in ("env", "channel", "build")}
CONFIG_KEYS = {key: flag.key for flag in fr.FLAGS if flag.kind == "config"
               for key in (flag.key, *flag.aliases)}  # "section.leaf" -> the flag it belongs to
_ACCESSORS = {"get", "getenv", "get_env", "pop"}


def _literal_reads(tree: ast.AST):
    """(scope, literal) for every string read through an accessor, subscript or `in`.

    A bare name bound at module level to a string (`KEY = "..."`) counts as that
    string, so `environ[KEY]` in the same file is a read of the key.
    """
    constants = {target.id: node.value.value for node in getattr(tree, "body", [])
                 if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
                 and isinstance(node.value.value, str)
                 for target in node.targets if isinstance(target, ast.Name)}

    def walk(node, scope):
        for child in ast.iter_child_nodes(node):
            inner = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else scope
            keys = []
            if isinstance(child, ast.Call):
                func = child.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                if name in _ACCESSORS:  # getenv("K") and getenv(key="K") alike; never default=
                    keys = [*child.args[:1], *(kw.value for kw in child.keywords if kw.arg in ("key", "name"))]
            elif isinstance(child, ast.Subscript) and isinstance(child.ctx, ast.Load):
                keys = [child.slice]
            elif isinstance(child, ast.Compare) and isinstance(child.ops[0], (ast.In, ast.NotIn)):
                keys = [child.left]
            for key in keys:
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    yield scope, key.value
                elif isinstance(key, ast.Name) and key.id in constants:
                    yield scope, constants[key.id]
            yield from walk(child, inner)
    yield from walk(tree, "<module>")


def python_reads(rel: str, source: str) -> set[tuple[str, str, str]]:
    reads = list(_literal_reads(ast.parse(source)))
    in_file = {literal for _, literal in reads}
    found = {(rel, scope, literal) for scope, literal in reads if literal in ENV_KEYS}
    for dotted, flag in CONFIG_KEYS.items():
        section, leaf = dotted.split(".")
        if section in in_file:
            found |= {(rel, scope, flag) for scope, literal in reads if literal == leaf}
    return found


_SHELL_FUNC = re.compile(r"^\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\)\s*\{")
_DIRECTIVE = re.compile(r"^\s*([A-Z]+)\s")


def shell_reads(rel: str, source: str) -> set[tuple[str, str, str]]:
    found, directive = set(), "<top>"
    for line in source.splitlines():
        match = _SHELL_FUNC.match(line) or (_DIRECTIVE.match(line) if rel.endswith("Dockerfile") else None)
        directive = match.group(1) if match else directive
        code = line.split("#", 1)[0] if not line.lstrip().startswith("#") else ""
        for key in ENV_KEYS:
            if re.search(rf"\$\{{?{key}\b|grep\b[^|]*['\"]?\^?{key}=", code):
                found.add((rel, directive, key))
    return found


def _sources():
    roots = [ROOT / "src", ROOT / "server", ROOT / "container"]
    for path in sorted(p for root in roots for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(ROOT).as_posix()
        if "node_modules" in rel or "__pycache__" in rel or rel == REGISTRY:
            continue
        text = path.read_text(errors="replace")
        if path.suffix == ".py" or (not path.suffix and text.startswith("#!") and "python" in text.split("\n", 1)[0]):
            yield rel, "py", text
        elif path.suffix == ".sh" or (not path.suffix and text.startswith("#!") and "sh" in text.split("\n", 1)[0]):
            yield rel, "sh", text
    for rel in ("woltspace", "Dockerfile", "container/Dockerfile"):
        if (ROOT / rel).is_file():
            yield rel, "sh", (ROOT / rel).read_text()


def scan() -> set[tuple[str, str, str]]:
    found = set()
    for rel, kind, text in _sources():
        found |= python_reads(rel, text) if kind == "py" else shell_reads(rel, text)
    return found


def test_flags_are_read_only_by_the_registry_and_declared_adapters():
    found = scan()
    assert found - ADAPTERS == set(), "a flag read outside the registry: route it through flag_registry"
    assert ADAPTERS - found == set(), "a declared adapter no longer reads its flag: drop the exception"


def test_a_new_direct_read_is_caught():
    source = '''
import os
def tunnel_ok():
    return os.environ.get("WOLTSPACE_PUBLIC_TUNNEL", "true") == "true"
def sharing():
    return os.getenv(key="WOLTSPACE_SHARING_ENABLED", default="1")
def owner():
    return "WOLTSPACE_TEAMS_OWNER_HOST" in os.environ and os.environ["WOLTSPACE_TEAMS_OWNER_HOST"]
def hints(config):
    return config.get("inbox", {}).get("native_hints")
KEY = "WOLTSPACE_PUBLIC_TUNNEL"
def through_a_constant(environ):
    return environ[KEY] if KEY in environ else None
def _sessions(config):
    return config.get("sessions", {})
def legacy(config):
    return _sessions(config)["keep_days"]
'''
    assert python_reads("x.py", source) == {
        ("x.py", "tunnel_ok", "WOLTSPACE_PUBLIC_TUNNEL"), ("x.py", "sharing", "WOLTSPACE_SHARING_ENABLED"),
        ("x.py", "through_a_constant", "WOLTSPACE_PUBLIC_TUNNEL"),
        ("x.py", "owner", "WOLTSPACE_TEAMS_OWNER_HOST"),
        ("x.py", "hints", "inbox.native_hints"), ("x.py", "legacy", "sessions.archive")}
    shell = 'start() {\n  if [ "${WOLTSPACE_SHARING_ENABLED:-1}" = 1 ]; then :; fi\n}\n'
    assert shell_reads("launcher", shell) == {("launcher", "start", "WOLTSPACE_SHARING_ENABLED")}


def test_writes_and_unrelated_fields_are_not_reads():
    source = '''
import os
os.environ["WOLTSPACE_PUBLIC_TUNNEL"] = "false"
os.environ.setdefault("WOLTSPACE_SHARING_ENABLED", "1")
def page(memory, parser):
    parser.add_argument("archive")
    return {"archive": memory / "archive", "enabled": True}
def message():
    return "set WOLTSPACE_PUBLIC_TUNNEL=false to stay local"
def other():
    return os.getenv("OTHER", default="WOLTSPACE_PUBLIC_TUNNEL")
'''
    assert python_reads("x.py", source) == set()
    shell = ("setup() {\n  sed -i 's/^# WOLTSPACE_PUBLIC_TUNNEL=false/WOLTSPACE_PUBLIC_TUNNEL=true/' \"$F\"\n"
             "  # $WOLTSPACE_PUBLIC_TUNNEL in a comment\n  export WOLTSPACE_PUBLIC_TUNNEL=false\n}\n")
    assert shell_reads("launcher", shell) == set()
