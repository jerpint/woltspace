"""One on/off rule for every feature flag the lodge reads.

Stdlib only, flat and free of flag names: the runtime readers and
flag_registry import it, so a flag means the same thing wherever it is read.

- on: JSON true, the number 1, or 1/true/yes/on in any case with spaces around;
- off: JSON false, the number 0, or 0/false/no/off the same way;
- anything else (missing, null, empty, another word, another number, a
  list): the caller's default, reported as not recognised. Nothing here raises.

The public tunnel keeps its own stricter rule (src/woltspace/tunnel_flag.py):
it fails closed, so an empty or mistyped value never opens a tunnel.
"""

from __future__ import annotations

ON_WORDS = frozenset({"1", "true", "yes", "on"})
OFF_WORDS = frozenset({"0", "false", "no", "off"})


def parse(raw, default: bool) -> tuple[bool, bool]:
    """(value, recognised): an on/off value, else (default, False)."""
    if isinstance(raw, bool):
        return raw, True
    if isinstance(raw, (int, float)) and raw in (0, 1):  # JSON 0/1 (or 0.0/1.0), as "0"/"1"
        return raw == 1, True
    if isinstance(raw, str):
        word = raw.strip().lower()
        if word in ON_WORDS:
            return True, True
        if word in OFF_WORDS:
            return False, True
    return default, False


def enabled(raw, default: bool = False) -> bool:
    """The value alone: `default` for anything that is not an on/off value."""
    return parse(raw, default)[0]


def switch(env_raw, config_raw, default: bool) -> tuple[bool, str]:
    """An environment override over a config value over a default, and which one
    decided ("env", "config" or "default"). An unrecognised value never decides."""
    for raw, source in ((env_raw, "env"), (config_raw, "config")):
        value, recognised = parse(raw, default)
        if recognised:
            return value, source
    return default, "default"
