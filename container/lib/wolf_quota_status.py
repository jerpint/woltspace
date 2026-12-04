"""In-process harness status-line entry point for Wolf's passive observers."""

import json
import os
import sqlite3
import sys

from env_compat import get_env
from sessions import SessionRegistry
from wolf_quota import PASSIVE, sample_statusline


def record(session, payload):
    if not session or not isinstance(payload, dict):
        return
    registry = SessionRegistry()
    row = registry.get(session, check_alive=False)
    if not row or row.get("harness") not in PASSIVE or not row.get("wolt") or not row.get("model"):
        return
    cwd, workdir = payload.get("cwd"), row.get("dir")
    if not isinstance(cwd, str) or not workdir or os.path.realpath(cwd) != os.path.realpath(workdir):
        return
    sample_statusline(registry.wolts_dir, row["wolt"], row["harness"], row["model"], payload)


if __name__ == "__main__":
    try:
        session = sys.argv[1] if len(sys.argv) > 1 else get_env("WOLTSPACE_WOLT_SESSION", "")
        record(session, json.load(sys.stdin))
    except (ValueError, OSError, sqlite3.Error):
        pass  # A presentation callback must never fail or expose its raw payload.
