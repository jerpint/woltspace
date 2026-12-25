"""
The wolt site shell - one light frame the lodge gives every wolt site.

The lodge owns how it works (a nav drawer whose page tree builds itself from
the files in wolt/site/, plus built-in About / Memory / Settings pages); the
wolt owns how it looks, through wolt/site/site.json. Nothing is ever copied
into a wolt's folder: the shell is two static files in the platform
(public/static/wolt-shell/) and one injected <script> line, next to the
livereload script serve_wolt_site already adds.

site.json (all optional):

    {
      "shell": true,                 # false = the wolt owns the whole site
      "title": "uxwolt",
      "tokens": {"accent": "#C4531E", "bg": "#F6F2EA", "ink": "#2a2622",
                 "muted": "#6b645b", "line": "#d9d2c4",
                 "display_font": "...", "body_font": "...", "emoji": "🦝"},
      "fonts_href": "https://fonts.googleapis.com/css2?...",   # opt-in web fonts
      "custom_css": "shell.css",     # loaded last inside the shell
      "header_html": "header.html",  # slot at the top of the drawer
      "footer_html": "footer.html"   # slot at the bottom of the drawer
    }

A single page opts out with <meta name="wolt-shell" content="off">, and the
lodge-wide kill switch is WOLTSPACE_SITE_SHELL=off.

Everything in the lodge is private by default - sites, apps and sparks - and
sits behind the lodge's own protection (localhost, or the tunnel's Access
gate). That is why the built-in Memory page may show boot files here. Sharing
is a separate, deliberate act through the lodge's one sharing mechanism, never
a site.json flag, and a shared site is served away from the lodge on its own
origin and its own auth: it never carries the Memory or Settings pages.

Usage:
    from site_shell import inject_shell, shell_manifest, memory_payload
"""

from __future__ import annotations

import html
import json
import os
import re
from pathlib import Path

import flag_parse

SHELL_ASSET_BASE = "/static/wolt-shell"

# The fields of wolt.json the shell may show. Anything else (secrets a wolt
# might have put there, lodge internals) never reaches a page.
WOLT_FIELDS = ("name", "display_name", "type", "role", "description", "harness", "model", "capabilities")

# Boot-file windows: the Memory page shows what a session actually boots with.
CONTEXT_LINES = 80
LEARNINGS_LINES = 40

# A wolt with thousands of files should still get a fast page.
MAX_PAGES = 400
MAX_DEPTH = 4
_SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv"}

_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_SHELL_OFF_RE = re.compile(
    r"""<meta[^>]+name\s*=\s*["']wolt-shell["'][^>]+content\s*=\s*["']off["']"""
    r"""|<meta[^>]+content\s*=\s*["']off["'][^>]+name\s*=\s*["']wolt-shell["']""",
    re.I,
)


_PAGE_CHAT_OFF_RE = re.compile(
    r"""<meta[^>]+name\s*=\s*["']wolt-page-chat["'][^>]+content\s*=\s*["']off["']"""
    r"""|<meta[^>]+content\s*=\s*["']off["'][^>]+name\s*=\s*["']wolt-page-chat["']""",
    re.IGNORECASE,
)


def load_site_config(sdir: Path) -> dict:
    """Read wolt/site/site.json. A missing or broken file means defaults."""
    try:
        data = json.loads((sdir / "site.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def shell_disabled_for_lodge() -> bool:
    """The lodge's kill switch, by the one on/off rule: on unless an off value."""
    return not flag_parse.enabled(os.environ.get("WOLTSPACE_SITE_SHELL"), True)


def shell_wanted(site_cfg: dict, page_html: str) -> bool:
    """Whether this page gets the shell: lodge switch, site.json, then the page."""
    if shell_disabled_for_lodge():
        return False
    if site_cfg.get("shell") is False:
        return False
    return not _SHELL_OFF_RE.search(page_html)


def lodge_chat_configured(wolts_dir) -> bool:
    """woltspace.json `page_lodge_chat.enabled`: off unless exactly true, and off when unreadable."""
    try:
        config = json.loads((Path(wolts_dir) / "woltspace.json").read_text())
        return config.get("page_lodge_chat", {}).get("enabled") is True
    except (OSError, ValueError, AttributeError):
        return False


def lodge_chat_switched_off() -> bool:
    """The lodge's kill switch WOLTSPACE_PAGE_LODGE_CHAT, by the one on/off rule: on unless an off value."""
    return not flag_parse.enabled(os.environ.get("WOLTSPACE_PAGE_LODGE_CHAT"), True)


def lodge_chat_wanted(wolts_dir, site_cfg: dict, page_html: str) -> bool:
    """Whether a site page gets "Ask in thread": the lodge's switches, site.json, then the page."""
    if lodge_chat_switched_off() or not lodge_chat_configured(wolts_dir):
        return False
    if site_cfg.get("page_chat") is False:
        return False
    return not _PAGE_CHAT_OFF_RE.search(page_html)


# Titles keyed by (mtime, size): the tree is rebuilt on every page view, but a
# page is only re-read when it changed, so a big site costs one stat per page.
_TITLE_CACHE: dict[str, tuple[int, int, str]] = {}
_TITLE_CACHE_MAX = 5000


def _page_title(path: Path) -> str:
    try:
        st = path.stat()
    except OSError:
        return path.stem
    key = str(path)
    hit = _TITLE_CACHE.get(key)
    if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[2]
    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            head = f.read(8192)
    except OSError:
        return path.stem
    m = _TITLE_RE.search(head)
    title = " ".join((html.unescape(m.group(1)).strip() if m else "").split()) or path.stem
    if len(_TITLE_CACHE) >= _TITLE_CACHE_MAX:
        _TITLE_CACHE.clear()
    _TITLE_CACHE[key] = (st.st_mtime_ns, st.st_size, title)
    return title


def _slot_files(site_cfg: dict) -> set[str]:
    """Files named as slots or custom css are parts of the shell, not pages."""
    names = set()
    for key in ("header_html", "footer_html", "custom_css"):
        value = site_cfg.get(key)
        if isinstance(value, str) and value:
            names.add(value.strip("/"))
    return names


def page_tree(sdir: Path, site_cfg: dict | None = None) -> list[dict]:
    """The site's html pages as a tree: index first, then pages, then folders.

    Titles come from each page's <title>. Dotfiles, _-prefixed names, build and
    dependency folders, and the shell's own slot files are skipped.
    """
    skip = _slot_files(site_cfg or {})
    count = 0

    def walk(d: Path, rel: str, depth: int) -> list[dict]:
        nonlocal count
        try:
            entries = list(d.iterdir())
        except OSError:
            return []
        entries.sort(key=lambda c: (c.name != "index.html", c.is_dir(), c.name.lower()))
        items: list[dict] = []
        for child in entries:
            if count >= MAX_PAGES:
                break
            name = child.name
            if name.startswith((".", "_")) or name in _SKIP_DIRS:
                continue
            path = f"{rel}{name}"
            if child.is_symlink():
                continue
            if child.is_dir():
                if depth >= MAX_DEPTH:
                    continue
                kids = walk(child, path + "/", depth + 1)
                if kids:
                    items.append({"dir": name, "path": path + "/", "children": kids})
            elif child.suffix.lower() in (".html", ".htm") and path not in skip:
                count += 1
                items.append({"title": _page_title(child), "path": path})
        return items

    return walk(sdir, "", 0) if sdir.is_dir() else []


def wolt_fields(wolt_dir: Path, wolt_name: str) -> dict:
    """The public-safe subset of wolt.json."""
    try:
        cfg = json.loads((wolt_dir / "wolt" / "wolt.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    fields = {k: cfg.get(k) for k in WOLT_FIELDS if cfg.get(k) not in (None, "")}
    fields.setdefault("name", wolt_name)
    fields.setdefault("type", "rodent")
    # A custom creature's own emoji; built-ins keep the shell's own table.
    from creature_types import get_custom
    custom = get_custom(fields["type"])
    if custom:
        fields["emoji"] = custom["emoji"]
    return fields


_CSS_TOKEN_KEYS = ("accent", "bg", "ink", "muted", "line", "display_font", "body_font")
_BAD_CSS_TOKEN_RE = re.compile(r"[;{}<>\\\x00-\x1f\x7f@]|(?:url|src|image|image-set|cross-fade)\s*\(", re.I)
#: A stylesheet can restyle the whole page, so the built-in pages load one only
#: from a host that serves nothing but fonts.
_BUILTIN_FONTS_PREFIX = "https://fonts.googleapis.com/"
_BAD_HREF_CHAR_RE = re.compile(r"""[\s\\"'<>`\x00-\x1f\x7f]""")


def clean_token(value: object) -> str:
    """Allow plain CSS color/font values; refuse rule breakouts, @-rules and what loads a file."""
    if not isinstance(value, str):
        return ""
    s = value.strip()
    if not s or len(s) > 200 or _BAD_CSS_TOKEN_RE.search(s):
        return ""
    return s


def clean_fonts_href(value: object) -> str:
    """Allow https:// (without userinfo) or single-slash local stylesheet paths."""
    if not isinstance(value, str):
        return ""
    s = value.strip()
    if not s or len(s) > 1024 or _BAD_HREF_CHAR_RE.search(s):
        return ""
    if s.startswith("/"):
        return "" if (s.startswith("//") or s[:4].lower() == "/%5c") else s
    from urllib.parse import urlsplit
    try:
        parsed = urlsplit(s)
        _ = parsed.port
    except ValueError:
        return ""
    if (
        parsed.scheme.lower() != "https"
        or not parsed.netloc
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or "@" in parsed.netloc
    ):
        return ""
    return s


def _clean_tokens(raw: object) -> dict:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for key in _CSS_TOKEN_KEYS:
        cleaned = clean_token(raw.get(key))
        if cleaned:
            out[key] = cleaned
    emoji = raw.get("emoji")
    if isinstance(emoji, str) and emoji.strip() and len(emoji.strip()) <= 32:
        out["emoji"] = emoji.strip()
    return out


def shell_manifest(
    wolt_name: str,
    wolt_dir: Path,
    sdir: Path,
    site_cfg: dict | None = None,
    *,
    builtin_tab: str | None = None,
) -> dict:
    """Everything the drawer needs, inlined into the page so it draws with no fetch."""
    cfg = load_site_config(sdir) if site_cfg is None else site_cfg
    site: dict = {}
    if isinstance(cfg.get("title"), str):
        site["title"] = cfg["title"]
    if "tokens" in cfg:
        tokens = _clean_tokens(cfg.get("tokens"))
        if tokens:
            site["tokens"] = tokens
    fonts_href = clean_fonts_href(cfg.get("fonts_href"))
    if fonts_href and (not builtin_tab or fonts_href.startswith(_BUILTIN_FONTS_PREFIX)):
        site["fonts_href"] = fonts_href
    for k in ("custom_css", "header_html", "footer_html"):
        if k in cfg:
            site[k] = cfg[k]
    manifest = {
        "v": 1,
        "wolt": wolt_fields(wolt_dir, wolt_name),
        "site": site,
        "tree": page_tree(sdir, cfg),
        "base": f"/wolt/{wolt_name}/site/",
        "builtin": f"/wolt/{wolt_name}/_/",
    }
    if builtin_tab:
        manifest["builtin_tab"] = builtin_tab
    return manifest


def _head(path: Path, n: int) -> tuple[str, int]:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return "", 0
    return "\n".join(lines[:n]), len(lines)


def memory_payload(wolt_dir: Path) -> dict:
    """The boot files, windowed the way a session reads them at start."""
    mem = wolt_dir / "wolt" / "memory"
    identity, _ = _head(mem / "identity.md", 10_000)
    context, context_lines = _head(mem / "context.md", CONTEXT_LINES)
    learnings, learnings_lines = _head(mem / "learnings.md", LEARNINGS_LINES)
    archive_dir = mem / "archive"
    archive = sorted(p.name for p in archive_dir.glob("*.md")) if archive_dir.is_dir() else []
    return {
        "identity": identity,
        "context": context, "context_lines": context_lines, "context_window": CONTEXT_LINES,
        "learnings": learnings, "learnings_lines": learnings_lines, "learnings_window": LEARNINGS_LINES,
        "archive": archive,
    }


def script_json(data) -> str:
    """JSON that is safe inside an inline <script>: no </script>, no line separators."""
    return (
        json.dumps(data, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace(" ", "\\u2028")
        .replace(" ", "\\u2029")
    )


def _shell_asset_version(name: str = "shell.js") -> str:
    """Changes whenever the installed asset does, so browsers and edge
    caches never keep serving the previous release's drawer."""
    try:
        shell = Path(__file__).resolve().parents[2] / "public" / "static" / "wolt-shell" / name
        stat = shell.stat()
        return f"{int(stat.st_mtime)}-{stat.st_size}"
    except OSError:
        return "0"


def shell_tags(manifest: dict, drawer: bool = True) -> str:
    """The manifest inline (so the drawer draws with no fetch), then shell.js."""
    tags = f"<script>window.__WOLT_SHELL__={script_json(manifest)};</script>"
    if drawer:
        tags += f'<script src="{SHELL_ASSET_BASE}/shell.js?v={_shell_asset_version()}"></script>'
    return tags


def inject_shell(page_html: str, manifest: dict) -> str:
    """Add the shell before </body> (or at the end when there is none)."""
    tags = shell_tags(manifest)
    idx = page_html.lower().rfind("</body>")
    if idx == -1:
        return page_html + tags
    return page_html[:idx] + tags + page_html[idx:]


def inject_lodge_selection(page_html: str, wolt_name: str) -> str:
    """Add lodge-selection.js (its wolt named on the tag) before </body>, or at the end."""
    tag = (f'<script src="{SHELL_ASSET_BASE}/lodge-selection.js?v={_shell_asset_version("lodge-selection.js")}"'
           f' data-wolt="{html.escape(wolt_name, quote=True)}"></script>')
    idx = page_html.lower().rfind("</body>")
    return page_html + tag if idx == -1 else page_html[:idx] + tag + page_html[idx:]
