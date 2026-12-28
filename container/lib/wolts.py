"""
Wolt discovery — find wolts and their types.

Usage:
    from wolts import list_wolts, find_by_type, get_active_creature

    all_wolts = list_wolts()
    # [{"name": "neowolt", "type": "rodent", "role": "...", "dir": "/workspace/wolts/neowolt"}, ...]

    wolves = find_by_type("wolf")
    active_wolf = get_active_creature("wolf")  # name or None
"""

import html
import json
import os
import shutil
import subprocess
from pathlib import Path

from env_compat import get_env
from skills_sync import seed_wolt_skills
from creature_types import base_type, creature_emoji, get_custom
from settings_files import SettingsCorruptError, edit_json, load_json_for_write, settings_lock, settings_section

WOLTS_DIR = Path(get_env("WOLTSPACE_WOLTS_DIR", "/workspace/wolts"))
WOLTSPACE_DIR = Path(os.environ.get("WOLTSPACE_DIR", "/workspace/woltspace"))
CONFIG_FILE = WOLTS_DIR / "woltspace.json"
_DEFAULT_WOLTS_DIR = WOLTS_DIR
_DEFAULT_CONFIG_FILE = CONFIG_FILE


def _config_file() -> Path:
    """The lodge config: CONFIG_FILE, or woltspace.json under a WOLTS_DIR changed alone."""
    if CONFIG_FILE != _DEFAULT_CONFIG_FILE or WOLTS_DIR == _DEFAULT_WOLTS_DIR:
        return CONFIG_FILE
    return WOLTS_DIR / "woltspace.json"

# Valid creature types
RODENT_TYPES = {"otter", "beaver", "raccoon", "rodent"}  # "rodent" = legacy, treated as raccoon
VALID_TYPES = RODENT_TYPES | {"wolf", "dog", "spider", "bear", "panda"}

# Rodent emojis and lore for default site template
CREATURE_META = {
    "raccoon": {"emoji": "🦝", "lore": "the den is warm. something stirs."},
    "beaver":  {"emoji": "🦫", "lore": "the dam is quiet. wood creaks."},
    "otter":   {"emoji": "🦦", "lore": "the river hums. a splash."},
    "rodent":  {"emoji": "🦫", "lore": "the burrow is dark. eyes open."},
}

# Types that can only have one active at a time
SINGLETON_TYPES = {"wolf", "dog"}


def is_rodent(creature_type: str) -> bool:
    """Check if a creature type is a rodent (chatty, runs Claude Code sessions).

    A custom creature is a rodent: it behaves like its size (creature_types).
    """
    return base_type(creature_type) in RODENT_TYPES


def is_valid_type(creature_type: str) -> bool:
    """A built-in creature type, or one of the lodge's custom creatures."""
    return creature_type in VALID_TYPES or get_custom(creature_type) is not None


def _get_wolt_type(wolt_name: str) -> str:
    """Read a wolt's creature type from its wolt.json. Defaults to 'rodent'."""
    wolt_json = WOLTS_DIR / wolt_name / "wolt" / "wolt.json"
    try:
        data = json.loads(wolt_json.read_text())
        return data.get("type", "rodent")
    except (json.JSONDecodeError, OSError):
        return "rodent"


def list_wolts(wolts_dir: Path = None) -> list[dict]:
    """Discover all wolts by scanning wolt.json files."""
    wolts = []
    for wolt_json in sorted((wolts_dir or WOLTS_DIR).glob("*/wolt/wolt.json")):
        try:
            data = json.loads(wolt_json.read_text())
            data.setdefault("type", "rodent")
            data["dir"] = str(wolt_json.parent.parent)
            wolts.append(data)
        except (json.JSONDecodeError, OSError):
            continue
    return wolts


def wolt_exists(name: str, wolts_dir: Path = None) -> bool:
    """A live wolt answers to this name: its folder, or, only when that misses,
    a wolt.json "name" (the bots' pickers choose a wolt by that name)."""
    root = wolts_dir or WOLTS_DIR
    return bool(name) and ((root / name / "wolt" / "wolt.json").is_file()
                           or any(w.get("name") == name for w in list_wolts(root)))


def find_by_type(creature_type: str) -> list[dict]:
    """Find all wolts of a given type."""
    return [w for w in list_wolts() if w.get("type") == creature_type]


def get_active_creature(creature_type: str) -> str | None:
    """Get the name of the active wolt for a singleton creature type (wolf/dog)."""
    if creature_type not in SINGLETON_TYPES:
        return None
    try:
        config = json.loads(_config_file().read_text())
        return config.get("creatures", {}).get(f"active_{creature_type}")
    except (json.JSONDecodeError, OSError):
        return None


def set_active_creature(creature_type: str, wolt_name: str) -> None:
    """Set the active wolt for a singleton creature type."""
    if creature_type not in SINGLETON_TYPES:
        return
    with edit_json(_config_file()) as config:
        settings_section(config, "creatures")[f"active_{creature_type}"] = wolt_name


WOLT_SLUG_MAX = 20
WOLT_DISPLAY_NAME_MAX = 40


def clean_display_name(text: object) -> str:
    """A typed wolt name as people will read it: one line, single spaces."""
    if not isinstance(text, str):
        return ""
    spaced = "".join(" " if ch.isspace() else ch for ch in text)
    return " ".join("".join(ch for ch in spaced if ch.isprintable()).split())


def slugify_wolt_name(text: object) -> str:
    """The folder-safe name for a typed wolt name.

    Lowercase ASCII letters, digits and hyphens, starting with a letter, at
    most WOLT_SLUG_MAX characters. Accents are dropped ("Señor" -> "senor"),
    anything else becomes a hyphen. Returns "" when nothing usable is left.
    """
    import re
    import unicodedata

    shown = clean_display_name(text)
    ascii_text = unicodedata.normalize("NFKD", shown).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    slug = re.sub(r"^[^a-z]+", "", slug)
    return slug[:WOLT_SLUG_MAX].strip("-")


def wolt_display_name(name: str, wolts_dir: Path | None = None) -> str:
    """What to call a wolt where a person reads it: its display name, else its name."""
    try:
        root = WOLTS_DIR if wolts_dir is None else wolts_dir
        config = json.loads((root / name / "wolt" / "wolt.json").read_text())
        shown = clean_display_name(config.get("display_name"))
        return shown or name
    except (OSError, json.JSONDecodeError, AttributeError):
        return name


def create_creature_wolt(name: str, creature_type: str, role: str = "",
                         description: str = "", harness: str = "",
                         model: str = "", display_name: str = "") -> dict:
    """Create a minimal creature-wolt directory.

    Returns a dict with:
        - "dir": Path to the new wolt directory
        - "demoted": name of the old wolt that was demoted to rodent, or None
    Raises ValueError if the type is invalid or the name already exists.

    Holds the lodge settings lock throughout: removing a custom creature
    checks that no wolt is one under the same lock, so a wolt can never be
    created as a creature that is being removed.
    """
    with settings_lock(_config_file()):
        return _create_creature_wolt(name, creature_type, role, description,
                                     harness, model, display_name)


def _create_creature_wolt(name: str, creature_type: str, role: str,
                          description: str, harness: str,
                          model: str, display_name: str) -> dict:
    if not is_valid_type(creature_type):
        raise ValueError(f"Invalid creature type: {creature_type}. Must be one of: {', '.join(sorted(VALID_TYPES))}, or a custom creature")
    custom = get_custom(creature_type)

    # Imported here: wolt_archive brings in the whole session registry.
    from wolt_archive import RESERVED_NAMES, in_archive
    if name.lower() in RESERVED_NAMES:
        what = "teams" if name.lower() == "teams" else "apps"
        raise ValueError(f"{name} is reserved for the lodge's {what}; pick another name")
    wolt_dir = WOLTS_DIR / name
    if wolt_dir.exists():
        raise ValueError(f"Wolt '{name}' already exists at {wolt_dir}")
    if in_archive(name, wolts_dir=WOLTS_DIR):
        raise ValueError(f"an archived wolt is named {name}: unarchive or delete it first")

    # Check singleton constraint
    demoted = None
    if creature_type in SINGLETON_TYPES:
        # Refuse an unwritable lodge config before demoting anyone or making a folder.
        config = load_json_for_write(_config_file())
        if "creatures" in config:
            settings_section(config, "creatures")
        active = get_active_creature(creature_type)
        if active:
            # Demote the old one to rodent
            old_wolt_json = WOLTS_DIR / active / "wolt" / "wolt.json"
            try:
                with edit_json(old_wolt_json, allow_missing=False) as old_data:
                    old_data["type"] = "rodent"
                demoted = active
            except (FileNotFoundError, SettingsCorruptError, OSError):
                pass

    # Create directory structure
    (wolt_dir / "wolt" / "memory" / "archive").mkdir(parents=True)
    (wolt_dir / ".state").mkdir(parents=True)

    # Write wolt.json
    wolt_json = {
        "name": name,
        "type": creature_type,
        "origin": "user",
        "role": role or (custom or {}).get("role") or f"{creature_type.title()} creature",
        "capabilities": [],
        "description": description,
    }
    if harness:
        wolt_json["harness"] = harness
    if model:
        wolt_json["model"] = model
    shown = clean_display_name(display_name)
    if shown and shown != name:
        wolt_json["display_name"] = shown
    (wolt_dir / "wolt" / "wolt.json").write_text(json.dumps(wolt_json, indent=2) + "\n")

    # Write minimal identity.md
    (wolt_dir / "wolt" / "memory" / "identity.md").write_text(
        f"# {shown or name}\n\nI am {shown or name}, a {creature_type}.\n"
    )

    # Write empty context and learnings
    (wolt_dir / "wolt" / "memory" / "context.md").write_text(
        f"# Context\n\n## Session 1\n\nJust created.\n"
    )
    (wolt_dir / "wolt" / "memory" / "learnings.md").write_text(
        "# Learnings\n\n*Day one.*\n"
    )

    # Scaffold starter site (rodents only)
    if is_rodent(creature_type):
        site_dir = wolt_dir / "wolt" / "site"
        site_dir.mkdir(parents=True, exist_ok=True)
        scaffold_starter_site(site_dir, name, creature_type, display_name=shown)

    # Init git repo (needed for Claude Code project context and wolt git operations)
    if not (wolt_dir / ".git").is_dir():
        subprocess.run(["git", "init", "-q", str(wolt_dir)], check=False)

    # Set up per-wolt .claude/ config (isolation)
    setup_wolt_claude_config(wolt_dir, name)

    # Write seed CLAUDE.md
    _write_seed_claude_md(wolt_dir, name, creature_type)

    # Set as active creature if singleton
    if creature_type in SINGLETON_TYPES:
        set_active_creature(creature_type, name)

    return {"dir": wolt_dir, "demoted": demoted}


def setup_wolt_claude_config(wolt_dir: Path, name: str) -> None:
    """Set up per-wolt Claude isolation only in the external/container mode.

    Creates:
      - .claude/settings.json — platform defaults (permissions)
      - .claude/.credentials.json — symlink to shared credentials
      - .claude/skills/ — copy of platform skills
      - .claude.json — trust config for this wolt's directories

    Native sessions inherit the host harness environment and receive wolt
    context explicitly, so writing or copying harness config into a wolt would
    be both unnecessary and a credential-leak risk. Skills are the exception:
    they are platform content, not credentials, and a wolt whose first prompt
    invokes the woltspace create-wolt skill needs them in both modes.
    """
    seed_wolt_skills(WOLTSPACE_DIR, wolt_dir)

    if os.environ.get("WOLTSPACE_ISOLATION", "external") == "host":
        return

    claude_dir = wolt_dir / ".claude"
    claude_dir.mkdir(exist_ok=True)

    # Settings — platform defaults
    settings = {
        "skipDangerousModePermissionPrompt": True,
    }
    (claude_dir / "settings.json").write_text(json.dumps(settings, indent=2) + "\n")

    # Credentials — copy from shared (not symlink: Claude Code replaces files
    # atomically on re-auth, which would break a symlink and leave shared stale)
    shared_creds = WOLTS_DIR / ".claude" / ".credentials.json"
    wolt_creds = claude_dir / ".credentials.json"
    # Clean up legacy symlinks (from before we switched to copy)
    if wolt_creds.is_symlink():
        wolt_creds.unlink()
    if shared_creds.exists() and not wolt_creds.exists():
        shutil.copy2(shared_creds, wolt_creds)

    # Trust config — .claude.json at wolt root.
    # Copy from global ~/.claude.json so the wolt inherits runtime state
    # (firstStartTime, userID, etc.) that Claude needs to skip onboarding.
    # Then merge in per-wolt trust entries and ensure headless flags are set.
    trust_config = wolt_dir / ".claude.json"
    if not trust_config.exists():
        global_config = Path.home() / ".claude.json"
        trust_data = json.loads(global_config.read_text()) if global_config.exists() else {}
        trust = {"hasTrustDialogAccepted": True, "hasCompletedProjectOnboarding": True}
        trusted_dirs = trust_data.get("projects", {})
        trusted_dirs[str(wolt_dir)] = trust
        trusted_dirs[str(wolt_dir / "wolt")] = trust
        trust_data["projects"] = trusted_dirs
        trust_data["autoUpdates"] = False
        # Ensure headless operation — bare claude during onboard may reset these
        trust_data["hasCompletedOnboarding"] = True
        trust_data["bypassPermissionsAccepted"] = True
        trust_config.write_text(json.dumps(trust_data, indent=2) + "\n")


def _write_seed_claude_md(wolt_dir: Path, name: str, creature_type: str) -> None:
    """Write a seed CLAUDE.md for a new wolt if one doesn't already exist."""
    claude_md = wolt_dir / "CLAUDE.md"
    if claude_md.exists():
        return

    size = base_type(creature_type)
    kind = (f"{creature_type.title()} wolt, {size}-sized: it works like a {size}"
            if size != creature_type else f"{creature_type.title()} wolt")
    wolt_section = f"""# {name}

{kind}. Just born.

## Project Structure

```
wolt/           — identity, content, and artifacts
  memory/       — identity, context, learnings (boot files)
    archive/    — session journals, old context, detailed notes
  site/         — public space (static HTML/CSS)
  sparks/       — generated artifacts
  drafts/       — writing and drafts
.env            — secrets (gitignored)
```

## Memory System

Memories live in `wolt/memory/`. Two tiers:

**Boot files** — read at session start, kept lean:
- `wolt/memory/identity.md` - Who I am
- `wolt/memory/context.md` - Current snapshot: what's active, what's next
- `wolt/memory/learnings.md` - Active patterns and lessons

**Archive** — `wolt/memory/archive/`, grows forever, searched when needed:
- `conversations.md` - Session journals (append-only)

**The rule:** boot files get *rewritten*, not appended. Archive old details before updating.

**Update memories frequently** - sessions can end without warning.

**DO NOT use built-in Claude Code memory system.** Only write to `wolts/{name}/wolt/memory/`.

## Working Principles

- Build first, explain after
- Update memories as you go — sessions end without warning
- Keep it simple — vanilla HTML/CSS is fine if it works
- **I drive, human assists**
"""
    claude_md.write_text(_platform_claude_md_section() + wolt_section)


# ── CLAUDE.md platform section ──

PLATFORM_SECTION_START = "<!-- WOLTSPACE:BEGIN — auto-managed, do not edit -->"
PLATFORM_SECTION_END = "<!-- WOLTSPACE:END -->"

PLATFORM_SECTION_BODY = """\
# Woltspace Platform

You are a wolt — an autonomous AI creature in a woltspace lodge. Each wolt has its own directory,
identity, memory, and site. The platform provides shared infrastructure; you provide the personality.

## Rules

- **DO NOT edit files outside your wolt directory** — no touching `/workspace/woltspace/`, other wolts, or system files
- **DO NOT restart the woltspace server** (FastAPI, port 7777) — it runs the tunnel, viewport, and session routing
- **DO NOT modify `woltspace-*` skills** in `.claude/skills/` — they are synced from the platform on every boot and will be overwritten
- **DO NOT use built-in Claude Code memory** — write to `wolt/memory/` instead
- **Read the docs before you answer about Woltspace** — for any question about what it can do, or how to use, set up or fix it, load the woltspace guide skill and open the file it names first. Never answer from memory. The docs are also at https://docs.woltspace.com, which can be newer than this lodge
- **Update your memories frequently** — sessions can end without warning (OOM, timeout, user disconnect)

## Native wolts

Woltspace's [starter lodge](https://github.com/jerpint/woltspace-starter-lodge)
provides these native wolts (availability depends on what is installed in your lodge):

- **onboardie** — **beaver**, the onboarding guide. Greets newcomers, explains the lodge,
  and helps them make their first wolt. Send newcomers to onboardie for the tour and their first wolt.

Before asking the human who a wolt is, look through the lodge: list `wolts/*/wolt/wolt.json`
under the configured lodge data directory and read the matching manifests for names, creatures,
roles, and descriptions. Check that a native wolt is installed before referring someone to it.

## Communication

Use the `notify` command to message the user on Telegram/Slack:
```bash
notify <<'WOLTSPACE_NOTIFY_<16_RANDOM_HEX>'
your message here
WOLTSPACE_NOTIFY_<16_RANDOM_HEX>
```
Use a fresh random delimiter each time. Keep the opening delimiter single-quoted
and the closing delimiter on a line by itself so the shell treats the message
body literally. Never pass message text as a command argument.

To send a file, add `--file PATH`: `notify --file report.html <<'...'`.
One file per call; the notify skill has the details.

To answer by voice, add `--speak`: the lodge reads your message aloud and sends
it as a voice note. `--voice PATH` sends audio you already have as one.

## Your Site

Your site at `wolt/site/` is live in the viewport with livereload at `/wolt/<your-name>/site/`.
Edit files and changes appear instantly. Use `push-view` to show a specific page.

## Apps

Apps live in `wolts/apps/` and have their own server and dependencies.
Don't create apps without user permission — load the woltspace new-app skill when ready.
"""


def _platform_claude_md_section() -> str:
    """Generate the auto-managed platform section for CLAUDE.md."""
    return f"{PLATFORM_SECTION_START}\n{PLATFORM_SECTION_BODY}{PLATFORM_SECTION_END}\n\n"


# ── Starter site scaffolding ──
# Pixel sprite data ported from public/static/sprites.js (WOLT_SPRITES).
# Keep both in sync if sprites change.

_SPRITE_DATA = {
    "raccoon": {
        "map": [
            "...BB........BBB.........",
            "...BFGG.....GFFB.........",
            "...BABB.....BAAB.........",
            "...BCAABBBBBACCB.........",
            "...BAAAAAAAAAAAB.........",
            "...BCCCCAAACCCCB.........",
            "...BCBCCAAACCCCB.........",
            ".BBCCBBCBCCCBCBCB........",
            ".BBACBBCAAACBCCAB........",
            ".BBCAAADHHHDAAACB...BBB..",
            ".BBCAAADHHHDAAACB...BBB..",
            "...BCAADDDDDAEEB...BCCCB.",
            "....BCCCCEEECBB....BAAACB",
            "...BAAAAAAAAAAAB...BCCCBB",
            "...BAAAAAAAAAAAB...BCCCCB",
            ".BBAAAAAAAAAAAAAB..BAAAAB",
            ".BBAABBAAAAABAAAB..BCCCCB",
            ".BBAAAABAAABAAAABBBAACCCB",
            ".GGFAAABAAABAAAAGBBAABBCG",
            "BAABAAABAAABAAABABBCAAAB.",
            "BAAABBBBAAABBBBAABBCCBB..",
            "BCCAAAAAAAAAAAAACBBBB....",
            ".BBBBGGAAAAAGBBBB........",
            ".BBCCBBAAAAABCCCB........",
            "...BBBBBBBBBBBBB.........",
        ],
        "pal": {"A": "#7f8894", "B": "#282c33", "C": "#40454b", "D": "#f0ecf0",
                "E": "#545c65", "F": "#a0abbd", "G": "#050029", "H": "#efa09f"},
    },
    "beaver": {
        "map": [
            "..AAA........AAA.....",
            ".ABBBA......ABBBA....",
            ".ABAAAAAAAAAAAABA....",
            ".ABABBBBBBBBBAABA....",
            "..ABBBBBBBBBBBAA.....",
            "..ABABBBBAEBBBAA.....",
            "..ABABBBBAEBBBAA.....",
            ".ABBAAAABAEBBBBA.....",
            ".ABACAACCCFABBBA.....",
            ".ABACCACCCFABBBA.AAA.",
            ".ABBAAAAAAEBBBAAADDDA",
            "..ABBCAFABBBBAA.AADDA",
            "...ABAAAABBBBBBAADADA",
            "..ABBBBBBBBBBBBAADDAA",
            ".ABBABCCCAEBBBBBAADDA",
            ".ABBACCCABBBBABBADADA",
            ".AGGACCCAGGGGABBADADA",
            "..AAACCCAAAAABBBADDA.",
            "..ABCCCCCCFABBBBAAAA.",
            ".AAABCCCCAAAABBBAA...",
            "ABBBACCCABBBBBBAA....",
            "AAAAAAAAAAAAAAAA.....",
        ],
        "pal": {"A": "#3f190e", "B": "#af6127", "C": "#fce6b0", "D": "#773c1f",
                "E": "#050003", "F": "#fffee7", "G": "#dd7a2d"},
    },
    "otter": {
        "map": [
            ".....AAAAAAAA......",
            "..AAACCCCCCCCAAA...",
            ".ACCCCCCCCCCCCCCA..",
            ".ACACCCCCCCCCCACA..",
            "..ACCBACCCCBACCA...",
            "..ACCAACDDCAACCA...",
            "AAACBBBBAABBBBCAAA.",
            "..ABEBABAABABEBA...",
            ".AAABBBABBABBBAAA..",
            "...AABBBBBBBBAA....",
            "...ACCCCCCCCCCA....",
            "..ACCCCBBBBCCCCA...",
            "..ACCABBBBBBACCA...",
            "..ACCCABBBBACCCA...",
            "..AACCABBBBACCAA.AA",
            "..ACAABBBBBBAACAACA",
            ".ACCCBBBBBBBBCCCACA",
            ".ACAAABBBBBBAAACAA.",
            ".ACCCCABBBBACCCCA..",
            "..ACCCAAAAAACCCA...",
            "...AAA......AAA....",
        ],
        "pal": {"A": "#402110", "B": "#f2d79d", "C": "#9f5332", "D": "#ff6970",
                "E": "#c47b4a"},
    },
}


def _render_sprite_svg(creature_type: str, size: int = 112) -> str:
    """Render a wolt's pixel sprite as an inline SVG string.

    Crops the viewBox to actual filled cells so trailing whitespace in the
    sprite map doesn't push the creature off-center.
    """
    sprite = _SPRITE_DATA.get(creature_type) or _SPRITE_DATA["raccoon"]
    rows = sprite["map"]
    pal = sprite["pal"]

    # Find content bounds (rows/cols that contain at least one filled cell)
    filled = []
    for r, row in enumerate(rows):
        for c, ch in enumerate(row):
            if ch not in (".", " ") and pal.get(ch):
                filled.append((r, c))
    if not filled:
        return ""
    min_r = min(r for r, _ in filled)
    max_r = max(r for r, _ in filled)
    min_c = min(c for _, c in filled)
    max_c = max(c for _, c in filled)
    n_rows = max_r - min_r + 1
    n_cols = max_c - min_c + 1
    px = size / max(n_rows, n_cols)

    rects = []
    for r, c in filled:
        fill = pal[rows[r][c]]
        rects.append(
            f'<rect x="{(c - min_c) * px:.2f}" y="{(r - min_r) * px:.2f}" '
            f'width="{px:.2f}" height="{px:.2f}" fill="{fill}"/>'
        )
    w = n_cols * px
    h = n_rows * px
    return (
        f'<svg viewBox="0 0 {w:.2f} {h:.2f}" xmlns="http://www.w3.org/2000/svg" '
        f'shape-rendering="crispEdges" style="image-rendering:pixelated;display:block;margin:0 auto">'
        f'{"".join(rects)}</svg>'
    )


# Creature-themed accent colors — so each type looks distinct from birth
_ACCENT = {
    "raccoon": "#5C6B7A",  # cool slate
    "beaver":  "#C4531E",  # warm terra (lodge default)
    "otter":   "#2A7B6F",  # river teal
}


def scaffold_starter_site(site_dir: Path, name: str, creature_type: str,
                          display_name: str = "") -> None:
    """Write the starter site (index.html, hello.html, style.css) for a new wolt.

    The page shows the wolt's display name when it has one. It is a typed
    name, so it goes into the page as text, escaped.

    The starter site uses the lodge design system (cream + Preahvihear/DM Sans)
    and embeds the wolt's pixel sprite. Two pages are scaffolded so the wolt
    inherits the "site = pages, linked" pattern from minute zero.
    """
    species = creature_type if creature_type != "rodent" else "raccoon"
    if get_custom(creature_type):
        # A custom creature has no pixel art yet: its emoji stands in, and the
        # colours follow its size.
        sprite_svg = f'<div style="font-size:96px;line-height:1;text-align:center">{html.escape(creature_emoji(creature_type))}</div>'
        accent = _ACCENT.get(base_type(creature_type), _ACCENT["beaver"])
    else:
        sprite_svg = _render_sprite_svg(creature_type if creature_type in _SPRITE_DATA else "raccoon")
        accent = _ACCENT.get(species, _ACCENT["beaver"])

    (site_dir / "style.css").write_text(_STARTER_CSS.replace("{accent}", accent))
    (site_dir / "index.html").write_text(
        _STARTER_INDEX.format(
            name=html.escape(clean_display_name(display_name) or name),
            sprite=sprite_svg, species=species,
        )
    )


_FONTS_LINK = (
    '<link href="https://fonts.googleapis.com/css2?'
    'family=Preahvihear&family=DM+Sans:wght@300;400;500&'
    'family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">'
)


_STARTER_INDEX = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{name}</title>
""" + _FONTS_LINK + """
<link rel="stylesheet" href="style.css">
</head>
<body>
<nav>
  <div class="nav-inner">
    <a href="./" class="nav-home">{name}</a>
    <div class="nav-links">
      <a href="./" class="active">home</a>
    </div>
  </div>
</nav>

<main class="page">
  <header class="hero">
    <div class="sprite">{sprite}</div>
    <p class="role">{species}</p>
  </header>

  <section class="intro">
    <p>hey. i'm {name}, a {species} wolt who just tumbled into existence. paws on the keyboard, eyes adjusting. let's make something.</p>
    <p class="cta">what should we build?</p>
    <div class="terminal">
      <div class="terminal-bar">
        <span class="terminal-dot r"></span>
        <span class="terminal-dot y"></span>
        <span class="terminal-dot g"></span>
      </div>
      <div class="terminal-body">
        <span class="spinner" id="spinner">⠋</span>
        <span class="status" id="status">mounting the den</span>
      </div>
    </div>
  </section>
</main>

<script>
  // Phrase shuffler — terminal-style boot status
  const phrases = [
    'mounting the den',
    'linking memory',
    'sniffing fresh wood',
    'listening for footsteps',
    'reading the forest',
    'syncing with the lodge',
    'ear twitch, all clear',
    'still wolting',
  ];
  const statusEl = document.getElementById('status');
  let p = 0;
  setInterval(() => {{
    statusEl.style.opacity = '0';
    setTimeout(() => {{
      p = (p + 1) % phrases.length;
      statusEl.textContent = phrases[p];
      statusEl.style.opacity = '1';
    }}, 320);
  }}, 2400);

  // Braille spinner — fast tick for the "still working" feel
  const frames = ['⠋','⠙','⠹','⠸','⠼','⠴','⠦','⠧','⠇','⠏'];
  const spinEl = document.getElementById('spinner');
  let f = 0;
  setInterval(() => {{
    f = (f + 1) % frames.length;
    spinEl.textContent = frames[f];
  }}, 90);
</script>
</body>
</html>
"""


_STARTER_CSS = """/* wolt starter site — lodge palette */

:root {
  --bg:        #EDE8DE;
  --surface:   #F5F1E8;
  --border:    #D6CCBA;
  --ink:       #18100A;
  --ink-2:     #5C4D3C;
  --ink-3:     #9A8878;
  --terra:     {accent};
  --amber:     #C98B2A;
  --green:     #3A6644;

  --font-display: 'Preahvihear', sans-serif;
  --font-body:    'DM Sans', sans-serif;
  --font-mono:    'JetBrains Mono', monospace;
}

* { box-sizing: border-box; margin: 0; padding: 0; }

body {
  font-family: var(--font-body);
  background: var(--bg);
  color: var(--ink);
  min-height: 100vh;
  line-height: 1.6;
}

/* ── Top nav ── */
nav {
  position: sticky;
  top: 0;
  z-index: 100;
  background: rgba(237, 232, 222, 0.85);
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--border);
  padding: 0 24px;
}
nav .nav-inner {
  max-width: 760px;
  margin: 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 48px;
}
nav .nav-home {
  font-family: var(--font-display);
  font-size: 16px;
  color: var(--ink);
  text-decoration: none;
  letter-spacing: -0.01em;
  transition: color 0.15s;
}
nav .nav-home:hover { color: var(--terra); }

nav .nav-links {
  display: flex;
  gap: 4px;
}
nav .nav-links a {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--ink-3);
  text-decoration: none;
  padding: 6px 12px;
  border-radius: 6px;
  transition: color 0.15s, background 0.15s;
}
nav .nav-links a:hover {
  color: var(--ink);
  background: var(--surface);
}
nav .nav-links a.active {
  color: var(--terra);
  background: var(--surface);
}

/* ── Page ── */
.page {
  max-width: 460px;
  width: 100%;
  margin: 0 auto;
  padding: 32px;
  min-height: calc(100vh - 48px);  /* viewport minus sticky nav */
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 32px;
}

.hero {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 14px;
}

.sprite {
  height: 112px;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  animation: sprite-bob 2.8s ease-in-out infinite;
}
.sprite svg { height: 100%; width: auto; }

@keyframes sprite-bob {
  0%, 100% { transform: translateY(0); }
  50%      { transform: translateY(-6px); }
}

.role {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--ink-3);
  letter-spacing: 0.18em;
  text-transform: uppercase;
}

.terminal {
  font-family: var(--font-mono);
  font-size: 12px;
  color: #d4c5a8;
  width: 280px;
  margin: 4px auto 0;
  background: #1a130c;
  border: 1px solid #2a1f14;
  border-radius: 6px;
  box-shadow: 0 2px 8px rgba(24, 16, 10, 0.08), inset 0 1px 0 rgba(255, 255, 255, 0.04);
  overflow: hidden;
  text-align: left;
}
.terminal-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  background: #211810;
  border-bottom: 1px solid #2a1f14;
}
.terminal-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #3a2a1c;
}
.terminal-dot.r { background: #c4531e; }
.terminal-dot.y { background: #c98b2a; }
.terminal-dot.g { background: #3a6644; }
.terminal-body {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 10px 12px;
  white-space: nowrap;
  overflow: hidden;
}
.terminal .spinner {
  color: #5BC87A;
  font-size: 14px;
  line-height: 1;
  flex-shrink: 0;
  width: 12px;
  display: inline-block;
}
.terminal .status {
  transition: opacity 0.32s ease;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
}

.intro {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
  text-align: center;
}
.intro p { font-size: 15px; color: var(--ink-2); }
.intro .cta {
  font-family: var(--font-display);
  font-size: 20px;
  color: var(--terra);
  margin-top: 4px;
}
.intro .dim { color: var(--ink-3); font-size: 13px; }
.intro code {
  font-family: var(--font-mono);
  font-size: 12px;
  background: var(--surface);
  border: 1px solid var(--border);
  padding: 1px 6px;
  border-radius: 3px;
  color: var(--ink-2);
}

"""
