"""The owner's chat message, typed at Claude Code's prompt as they would type it there.

Only into an empty input line, also while a turn runs: Claude Code queues it. Everything else goes as mail, as
before: a draft or a dialog on screen, or words that Enter would read as something other than a message.
"""

from __future__ import annotations

import re

SGR = re.compile(r"\x1b\[([0-9;:]*)m")
ESCAPE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
LONGEST = 6000
PASTED = re.compile(r'\s*<pasted_content id="(\w+)">\n(.*)\n</pasted_content id="\1">\s*', re.S)


def unwrapped(prompt: str) -> str:
    """What was pasted, when Claude Code reports a long paste between its tags; else the prompt as it is."""
    found = PASTED.fullmatch(prompt)
    return found[2] if found else prompt


def typeable(text: str) -> bool:
    """Whether typed text followed by Enter sends exactly this message."""
    return bool(text) and not (
        len(text) > LONGEST
        or text[0] in "/!#&"  # a command of the engine's
        or text.endswith("\\")  # Enter would add a line
        or re.search(r"(?:^|\s)@\S*$", text)  # Enter would pick a file
        or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", text))


def _words(line: str) -> str:
    """A captured line without its colours, its suggested (dim) text and the cursor on that."""
    parts, dim, inverse, at = [], False, False, 0
    for found in [*SGR.finditer(line), None]:
        text = ESCAPE.sub("", line[at:found.start() if found else len(line)])
        if text:
            parts.append((text, dim, inverse))
        if not found:
            break
        at = found.end()
        codes = iter(int(x) if x.isdigit() else 0 for x in re.split("[;:]", found[1]))
        for code in codes:
            if code in (38, 48):  # a colour's own numbers are not codes
                for _ in range({5: 1, 2: 3}.get(next(codes, 0), 0)):
                    next(codes, 0)
            elif code == 0:
                dim = inverse = False
            elif code in (2, 22):
                dim = code == 2
            elif code in (7, 27):
                inverse = code == 7
    kept = []
    for i, (text, faint, cursor) in enumerate(parts):
        if not faint and not (cursor and i + 1 < len(parts) and parts[i + 1][1]):
            kept.append(text)
    return "".join(kept).strip()


def empty(screen: str) -> bool:
    """Whether the input line is there with nothing in it: "❯" alone between two rules."""
    lines = [_words(line) for line in screen.splitlines()]
    at = next((i for i in range(len(lines) - 1, -1, -1) if lines[i] == "❯"), 0)
    return 0 < at < len(lines) - 1 and lines[at - 1].startswith("───") and lines[at + 1].startswith("───")


def idle(screen: str) -> bool:
    """An empty prompt with no turn running."""
    return empty(screen) and "esc to interrupt" not in ESCAPE.sub("", screen.rsplit("❯", 1)[-1])
