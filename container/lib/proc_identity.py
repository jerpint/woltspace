"""Who a pid is: its start time, its parent, its name. Shared by apps and session teardown.

A pid alone names nobody: pids are reused. (pid, start time) does, read from
/proc/<pid>/stat where there is procfs and from `ps lstart` (fixed locale and
zone) where there is not. procps derives lstart on Linux and it can move by a
second between two calls, so it is never used there. Anything unreadable is
None: a caller that would signal a process must then leave it alone.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

PROCFS = Path("/proc/self/stat").exists()


def proc_stat(pid: int) -> list[str] | None:
    """/proc/<pid>/stat fields from the state letter on, or None when they can't be read."""
    try:
        text = Path(f"/proc/{int(pid)}/stat").read_text()
        fields = text[text.rindex(")") + 2:].split()  # [0] state, [1] ppid, [2] pgrp, [19] start time
        int(fields[2])
        fields[19]
    except (OSError, ValueError, IndexError):
        return None
    return fields


def ps(pid: int, fields: str, timeout: float = 5) -> str:
    """`ps -o <fields>` for one pid, in a fixed locale and zone so its dates compare; "" on failure."""
    try:
        return subprocess.run([os.environ.get("WOLTSPACE_PS_BIN", "ps"), "-ww", "-o", fields, "-p", str(pid)],
                              capture_output=True, text=True, timeout=timeout, check=False,
                              env={**os.environ, "LC_ALL": "C", "TZ": "UTC"}).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def start_time(pid: int, timeout: float = 5) -> str | None:
    """The start time of a live pid, or None: gone, a zombie, or unreadable."""
    if PROCFS:
        stat = proc_stat(pid)
        return stat[19] if stat and stat[0] != "Z" else None
    out = ps(pid, "stat=,lstart=", timeout).split(None, 1)
    return out[1] if len(out) == 2 and not out[0].startswith("Z") else None


def table(timeout: float = 5) -> dict[int, tuple[int, str]] | None:
    """Every process as pid -> (parent pid, name), or None when it can't be read."""
    procs: dict[int, tuple[int, str]] = {}
    if PROCFS:
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                text = (entry / "stat").read_text()
                procs[int(entry.name)] = (int(text[text.rindex(")") + 2:].split()[1]),
                                          text[text.index("(") + 1:text.rindex(")")])
            except (OSError, ValueError, IndexError):
                continue  # exited while we looked
        return procs or None
    try:
        out = subprocess.run([os.environ.get("WOLTSPACE_PS_BIN", "ps"), "-axo", "pid=,ppid=,comm="],
                             capture_output=True, text=True, timeout=timeout, check=True,
                             env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        parts = line.split(None, 2)
        try:
            procs[int(parts[0])] = (int(parts[1]), os.path.basename(parts[2]) if len(parts) > 2 else "")
        except (ValueError, IndexError):
            continue
    return procs or None
