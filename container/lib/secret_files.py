"""The lodge's one list of what a secret looks like: file names, and token shapes.

backup.py, seed.py (through src/woltspace/secret_files.py) and outbox.py all read
it, so a credential one of them refuses is refused by the others. Stdlib only.
"""

from __future__ import annotations

import re
from pathlib import PurePath

#: (rule, what it matches), in the words a backup manifest prints.
RULES = (
    ("dotenv", ".env or .env.* at any depth, except .example / .sample templates"),
    ("claude-credentials", ".credentials.json* directly inside a .claude directory"),
    ("codex-auth", "auth.json directly inside a .codex directory"),
    ("antigravity-auth", "antigravity-oauth-token directly inside a .gemini/antigravity-cli directory"),
    ("antigravity-credential", "credential-user-scope directly inside a .gemini/antigravity-config or .config/antigravity directory"),
    ("platform-config", ".space/platform/config.json at the data root (bot tokens)"),
    ("auth-file", "auth.json (opencode, pi, hermes), .credentials.json, credentials.json, secrets.json or token.json"),
    ("github-cli", "hosts.yml directly inside a gh directory"),
    ("ssh-folder", "anything under .ssh except *.pub, known_hosts, authorized_keys and config"),
    ("ssh-key", "id_rsa, id_ed25519 and the other default key names"),
    ("key-file", "*.pem, *.key, *.p12, *.pfx"),
    ("password-file", ".netrc, .git-credentials, .pgpass"),
    ("aws-credentials", "credentials or config directly inside a .aws directory"),
    ("password-vault", "*.kdbx, *.kdb, *.1pif, and *.agilekeychain or *.opvault with everything in them"),
)

_DOTENV_TEMPLATE_SUFFIXES = (".example", ".sample")
_AUTH_NAMES = frozenset({
    "auth.json", ".credentials.json", "credentials.json", "secrets.json", "token.json",
})
_SSH_PUBLIC_NAMES = frozenset({"known_hosts", "authorized_keys", "config"})
_SSH_KEY_NAMES = frozenset({
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "id_ecdsa_sk", "id_ed25519_sk",
})
_KEY_SUFFIXES = (".pem", ".key", ".p12", ".pfx")
_PASSWORD_FILE_NAMES = frozenset({".netrc", ".git-credentials", ".pgpass"})
_VAULT_SUFFIXES = (".kdbx", ".kdb", ".1pif")
_VAULT_FOLDER_SUFFIXES = (".agilekeychain", ".opvault")

#: Token shapes, for a reader that may open the file (a seed). Backups and sends
#: judge names only.
SECRET_CONTENT = re.compile(
    rb"(?:gh[ps]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|"
    rb"npm_[A-Za-z0-9]{20,}|pypi-[A-Za-z0-9_-]{20,}|"
    rb"xox(?:a|b|p|r|s)-[A-Za-z0-9-]{20,}|glpat-[A-Za-z0-9_-]{20,}|"
    rb"AKIA[0-9A-Z]{16}|AIza[A-Za-z0-9_-]{35}|AGE-SECRET-KEY-1[0-9A-Z]{20,}|"
    rb"(?<![0-9])[0-9]{8,10}:[A-Za-z0-9_-]{35}(?![A-Za-z0-9_-])|"  # a Telegram bot token
    rb"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----)"
)


def secret_rule(path: PurePath) -> str | None:
    """Which rule a path trips, if any. Names only, without regard to case:
    on a Mac `ID_RSA` is `id_rsa`."""
    parts = [part.lower() for part in path.parts]
    if not parts:
        return None
    name = parts[-1]
    grandparent, parent = ["", "", *parts[:-1]][-2:]
    if name == ".env" or name.startswith(".env.") and not name.endswith(_DOTENV_TEMPLATE_SUFFIXES):
        return "dotenv"
    if parent == ".claude" and name.startswith(".credentials.json"):
        return "claude-credentials"
    if parent == ".codex" and name == "auth.json":
        return "codex-auth"
    if (name == "antigravity-oauth-token" or name.startswith(".seed.")) and (
            grandparent, parent) == (".gemini", "antigravity-cli"):
        return "antigravity-auth"
    if name == "credential-user-scope" and (grandparent, parent) in (
            (".gemini", "antigravity-config"), (".config", "antigravity")):
        return "antigravity-credential"
    if parts == [".space", "platform", "config.json"]:
        return "platform-config"
    if name in _AUTH_NAMES:
        return "auth-file"
    if parent == "gh" and name in ("hosts.yml", "hosts.yaml"):
        return "github-cli"
    if ".ssh" in parts[:-1] and not (name.endswith(".pub") or name in _SSH_PUBLIC_NAMES):
        return "ssh-folder"
    if name in _SSH_KEY_NAMES:
        return "ssh-key"
    if name.endswith(_KEY_SUFFIXES):
        return "key-file"
    if name in _PASSWORD_FILE_NAMES:
        return "password-file"
    if parent == ".aws" and name in ("credentials", "config"):
        return "aws-credentials"
    if name.endswith(_VAULT_SUFFIXES) or any(part.endswith(_VAULT_FOLDER_SUFFIXES) for part in parts):
        return "password-vault"
    return None
