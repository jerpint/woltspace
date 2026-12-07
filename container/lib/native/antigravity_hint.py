"""Antigravity hooks (PreInvocation and Stop): inbox hints for a running agy session.

agy runs these from the workspace's .agents/hooks.json (native_adapters.install_antigravity_hooks)
with the session's own environment. Outside a woltspace launch (no WOLTSPACE_NATIVE_DIR, or
another kind) they answer {} and do nothing.

- pre: before each model call. The turn is busy (only this hook ever says so); a hint the
  lodge placed meanwhile is claimed with one rename and injected as a system message, so a
  long job sees its mail at its next step.
- stop: the turn ended. Idle again; an unclaimed hint is dropped and the lodge is told
  (turn_end), so its wake pastes the hint into the input box, now on screen. Never reads mail.
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from native_adapters import AGY_BUSY_TTL, HINT, KINDS, RETIRED, announce_ready, write_state  # noqa: E402


def main(event: str) -> dict:
    directory, attempt = os.environ.get("WOLTSPACE_NATIVE_DIR"), os.environ.get("WOLTSPACE_NATIVE_ATTEMPT", "")
    if not directory or os.environ.get("WOLTSPACE_NATIVE_KIND") != KINDS["antigravity"]:
        return {}
    directory = Path(directory)
    if not directory.is_dir() or (directory / RETIRED).exists():
        return {}
    if event == "pre":
        write_state(directory, True, ttl=AGY_BUSY_TTL)
        claimed = directory / f".claimed.{os.getpid()}"
        try:
            os.rename(directory / HINT, claimed)
        except FileNotFoundError:
            return {}
        text = claimed.read_text().strip()
        claimed.unlink()
        return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]} if text else {}
    if event == "stop":
        (directory / HINT).unlink(missing_ok=True)  # the wake below hints again if mail is still queued
        write_state(directory, False)
        announce_ready(attempt, "turn_end")
    return {}


if __name__ == "__main__":
    try:
        sys.stdin.read()  # the event payload: nothing in it is needed
    except (OSError, ValueError):
        pass
    try:
        out = main(sys.argv[1] if len(sys.argv) > 1 else "")
    except Exception:  # a hook must never stop the agent
        out = {}
    print(json.dumps(out))
