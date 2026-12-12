"""A wolt's look for the Lodge page: read a theme file, keep only token overrides that are safe, report the rest.

The file is text a wolt wrote and the owner's page will show it, so nothing of it reaches the page as written:
each line must be `name: value` with a name from the page's own list (theme-tokens.json, built from @theme in
web/src/index.css) and a value of that name's kind; the value is parsed and written out again. What comes out is
only {"--name": "value"} pairs. Anything else is dropped and reported by line number and reason, never by its text.
Colours that draw text or icons must stay opaque, and text must keep a least contrast on its background (both lists
come from theme-tokens.json, so the page and this module agree). Any failure means the default look.
Standard library only.

The file sits at a fixed place inside the wolt's folder, <wolt folder>/wolt/lodge-theme.txt, and is reached by
opening the folder and then each step below it relative to the one before, never following a link and never
looking a path up twice. Limits: this guards against links and swapped folders inside the wolt's folder; a process
running as the same user with free access to the disk is not something a file reader can stop. Files with more than
one hard link are refused, since a hard link can't be told apart from the original.

    python3 theme.py --check FILE --tokens path/to/theme-tokens.json
"""

import json
import os
import re
import stat
import sys
from pathlib import Path

MAX_BYTES = 16 * 1024
MAX_LINES = 200
PLACE = ("wolt", "lodge-theme.txt")  # where the theme sits inside a wolt's folder

LINE = re.compile(r"([a-z][a-z0-9-]{0,47})[ \t]*:[ \t]*(\S(?:.*\S)?)")
HEX = re.compile(r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})")
PX = re.compile(r"(\d{1,3})(\.\d)?px")
PRINTABLE = re.compile(r"[\x20-\x7e\t]*")


class ThemeError(Exception):
    """Why a theme file gives the default look. Its message is always one of ours, never the file's text."""


def load_tokens(path):
    """The rules from theme-tokens.json: {"tokens": {name: {...}}, "pairs": [...]}. Raises if the file is not one."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    kinds, tokens = data["kinds"], {}
    for name, t in data["tokens"].items():
        kind = t["kind"]
        if kind == "color":
            tokens[name] = {"kind": "color", "default": t["default"].lower(), "opaque": t.get("opaque") is True}
        elif kind in ("text", "radius"):
            tokens[name] = {"kind": kind, "min": float(kinds[kind]["min"]), "max": float(kinds[kind]["max"]), "default": t["default"]}
    pairs = []
    for p in data["pairs"]:
        names = [p["fg"], p["bg"]] + ([p["over"]] if p.get("over") else [])
        if not all(n.startswith("#") or tokens.get(n, {}).get("kind") == "color" for n in names):
            raise ValueError("a contrast pair names an unknown colour")
        pairs.append({"fg": p["fg"], "bg": p["bg"], "over": p.get("over"), "min": float(p["min"])})
    return {"tokens": tokens, "pairs": pairs}


def _value(kind, raw, token):
    """The value written out again from its parts, or None."""
    if kind == "color":
        m = HEX.fullmatch(raw)
        return "#" + m.group(1).lower() if m else None
    m = PX.fullmatch(raw)
    if not m:
        return None
    n = float(m.group(1) + (m.group(2) or ""))
    return f"{n:g}px" if token["min"] <= n <= token["max"] else None


def _rgba(hexcolor):
    h = hexcolor.lstrip("#")
    if len(h) in (3, 4):
        h = "".join(c * 2 for c in h)
    h = h + "ff" if len(h) == 6 else h
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4, 6))


def _over(top, under):
    """`top` drawn over an opaque `under`, as an opaque hex colour."""
    t, u = _rgba(top), _rgba(under)
    a = t[3] / 255
    return "#" + "".join(f"{round(t[i] * a + u[i] * (1 - a)):02x}" for i in range(3))


def _luminance(hexcolor):
    def chan(c):
        c = c / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b, _ = _rgba(hexcolor)
    return 0.2126 * chan(r) + 0.7152 * chan(g) + 0.0722 * chan(b)


def contrast(a, b):
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _pair_contrast(p, look):
    get = lambda n: n if n.startswith("#") else look[n]
    bg = get(p["bg"])
    if p["over"]:
        bg = _over(bg, get(p["over"]))
    return contrast(get(p["fg"]), bg)


def parse(text, rules):
    """Theme text -> {"vars": {"--name": value}, "dropped": [{"line": n, "why": reason}]}. Never echoes the text."""
    tokens, pairs = rules["tokens"], rules["pairs"]
    dropped, kept = [], {}  # kept: name -> (line, value)
    lines = text.split("\n")
    if len(lines) > MAX_LINES:
        dropped.append({"line": MAX_LINES + 1, "why": f"only the first {MAX_LINES} lines are read"})
        lines = lines[:MAX_LINES]
    for i, line in enumerate(lines, 1):
        line = line.removesuffix("\r").strip(" \t")
        if not line or line.startswith("#"):
            continue
        if not PRINTABLE.fullmatch(line):
            dropped.append({"line": i, "why": "only plain ASCII text is allowed"})
            continue
        m = LINE.fullmatch(line)
        if not m:
            dropped.append({"line": i, "why": "not a 'name: value' line"})
            continue
        name, raw = m.groups()
        token = tokens.get(name)
        if not token:
            dropped.append({"line": i, "why": "not a name a theme may change"})
            continue
        value = _value(token["kind"], raw, token)
        if value is None:
            why = {"color": "a colour must be #rgb, #rgba, #rrggbb or #rrggbbaa",
                   "text": f"a type size must be px from {token.get('min', 0):g} to {token.get('max', 0):g}",
                   "radius": f"a radius must be px from {token.get('min', 0):g} to {token.get('max', 0):g}"}[token["kind"]]
            dropped.append({"line": i, "why": why})
            continue
        if token.get("opaque") and _rgba(value)[3] != 255:
            dropped.append({"line": i, "why": "this colour draws text or icons, or sits under them: it must be opaque"})
            continue
        if name in kept:
            dropped.append({"line": kept[name][0], "why": f"replaced by line {i}"})
        kept[name] = (i, value)
    # the contrast floor: a pair that reads badly drops the overrides it is made of, until every pair reads
    while True:
        look = {n: t["default"] for n, t in tokens.items() if t["kind"] == "color"} | {n: v for n, (_, v) in kept.items()}
        culprits = {n for p in pairs if _pair_contrast(p, look) < p["min"]
                    for n in (p["fg"], p["bg"], p["over"]) if n in kept}
        if not culprits:
            break
        for n in sorted(culprits):
            dropped.append({"line": kept.pop(n)[0], "why": "too little contrast: text would be hard to read"})
    dropped.sort(key=lambda d: d["line"])
    return {"vars": {f"--{n}": v for n, (_, v) in sorted(kept.items())}, "dropped": dropped}


def _read_fd(fd):
    """The text of an open file, checked; closes nothing."""
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode):
        raise ThemeError("the theme file is not a plain file")
    if st.st_nlink != 1:
        raise ThemeError("the theme file has more than one link")
    if st.st_size > MAX_BYTES:
        raise ThemeError(f"the theme file is over {MAX_BYTES // 1024} KB")
    data = os.read(fd, MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ThemeError(f"the theme file is over {MAX_BYTES // 1024} KB")
    if b"\0" in data:
        raise ThemeError("the theme file is not text")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise ThemeError("the theme file is not UTF-8 text") from None


DIR = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
LEAF = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
SAFE = os.open in os.supports_dir_fd and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY")


def read(folder):
    """The theme text of the wolt whose folder this is, or raises ThemeError. Walks down by open folders, no links."""
    if not SAFE:
        raise ThemeError("this system can't read a theme safely")
    fds = []
    try:
        try:
            fds.append(os.open(os.fspath(folder), DIR))
        except OSError:
            raise ThemeError("the wolt's folder can't be opened (links are not followed)") from None
        for step in PLACE[:-1]:
            try:
                fds.append(os.open(step, DIR, dir_fd=fds[-1]))
            except FileNotFoundError:
                raise ThemeError("no theme file") from None
            except OSError:
                raise ThemeError("the theme file can't be opened (links are not followed)") from None
        try:
            fds.append(os.open(PLACE[-1], LEAF, dir_fd=fds[-1]))
        except FileNotFoundError:
            raise ThemeError("no theme file") from None
        except OSError:
            raise ThemeError("the theme file can't be opened (links are not followed)") from None
        return _read_fd(fds[-1])
    finally:
        for fd in fds:
            os.close(fd)


def theme(folder, tokens_path):
    """What the connector calls with a wolt's folder: never raises; any failure is the default look plus one reason."""
    try:
        return parse(read(folder), load_tokens(tokens_path))
    except ThemeError as e:
        return {"vars": {}, "dropped": [{"line": 0, "why": str(e)}]}
    except Exception:
        return {"vars": {}, "dropped": [{"line": 0, "why": "the theme could not be read"}]}


def check(file, tokens_path):
    """For a wolt checking its own file before the owner picks it: the same rules, the file opened without following a link."""
    try:
        fd = os.open(os.fspath(file), LEAF)
    except OSError:
        return {"vars": {}, "dropped": [{"line": 0, "why": "the theme file can't be opened (links are not followed)"}]}
    try:
        return parse(_read_fd(fd), load_tokens(tokens_path))
    except ThemeError as e:
        return {"vars": {}, "dropped": [{"line": 0, "why": str(e)}]}
    except Exception:
        return {"vars": {}, "dropped": [{"line": 0, "why": "the theme could not be read"}]}
    finally:
        os.close(fd)


def main(argv):
    if len(argv) != 5 or argv[1] != "--check" or argv[3] != "--tokens":
        print(__doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
        return 2
    out = check(argv[2], argv[4])
    for name, value in out["vars"].items():
        print(f"ok      {name[2:]}: {value}")
    for d in out["dropped"]:
        print(f"dropped line {d['line']}: {d['why']}")
    return 0 if not out["dropped"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
