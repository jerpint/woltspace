"""Shared cloudflared tunnel helpers.

Used by:
- apps.py (per-app tunnels)
- server/tunnel.py (lodge tunnel)
"""

import ipaddress
import os
import re
import signal
import subprocess
import tempfile
import time
from pathlib import Path


def _private(path, flags):
    """Open a cloudflared log owner-only: it can print TUNNEL_* env, the token too."""
    return os.open(path, flags, 0o600)


def _control_plane_port() -> int:
    raw = (os.environ.get("WOLTSPACE_PORT") or os.environ.get("PORT") or "7777").strip()
    return int(raw) if raw.isdigit() else 7777


def _is_loopback_host(host: str) -> bool:
    """localhost, *.localhost or a loopback IP, with or without a port or brackets."""
    host = host.strip().lower()
    if host.startswith("["):
        host = host[1:].partition("]")[0]
    elif host.count(":") == 1:
        host = host.partition(":")[0]
    host = host.rstrip(".")
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or bool(getattr(ip, "ipv4_mapped", None) and ip.ipv4_mapped.is_loopback)


def _refuse_in_test() -> None:
    if os.environ.get("WOLTSPACE_TEST", "").strip().lower() in {"1", "true", "yes", "on"}:
        raise RuntimeError("refusing to start cloudflared when WOLTSPACE_TEST is set")


def start_cloudflared(
    port: int, host_header: str | None = None, log_path: str | None = None
) -> dict:
    """Start a cloudflared quick tunnel to a local port.

    Args:
        port: local port to tunnel to
        host_header: value for --http-host-header (None to skip)
        log_path: reuse this log (truncated) instead of a new temp file

    Returns:
        {"url": str, "pid": int, "log_file": str}

    Raises:
        RuntimeError: if tunnel fails to start within 15s
        ValueError: a loopback host header on the lodge's own port, which would
            make every public visitor look local to the lodge
    """
    if host_header and int(port) == _control_plane_port() and _is_loopback_host(host_header):
        raise ValueError("refusing a loopback host header on the lodge port")
    _refuse_in_test()
    log_file = tempfile.mktemp(suffix="-cloudflared.log")
    if log_path:
        log_file = log_path
    cmd = ["cloudflared", "tunnel", "--url", f"http://localhost:{port}"]
    if host_header:
        cmd += ["--http-host-header", host_header]

    with open(log_file, "w", opener=_private) as lf:
        proc = subprocess.Popen(
            cmd,
            stdout=lf,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    # Poll log for tunnel URL (up to 15s)
    url = ""
    for _ in range(30):
        time.sleep(0.5)
        if proc.poll() is not None:
            raise RuntimeError(f"cloudflared exited with code {proc.returncode}")
        try:
            with open(log_file) as f:
                content = f.read()
            m = re.search(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com", content)
            if m:
                url = m.group(0)
                break
        except Exception:
            pass

    if not url:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        raise RuntimeError("cloudflared tunnel failed to start — is cloudflared installed?")

    return {"url": url, "pid": proc.pid, "log_file": log_file}


CLOUDFLARED_NEEDLE = "cloudflared"


def process_command(pid: int, *, ps_bin: str | None = None, runner=subprocess.run) -> str:
    """The full command line of a pid, on Linux and macOS alike.

    `-ww` is load-bearing: without it ps truncates to the terminal width, so a
    long argv stops matching whenever the window is narrow — or absent.
    """
    if pid is None or pid <= 0:
        return ""
    binary = ps_bin or os.environ.get("WOLTSPACE_PS_BIN", "ps")
    try:
        result = runner(
            [binary, "-ww", "-o", "command=", "-p", str(pid)],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (subprocess.SubprocessError, OSError):
        return ""
    stdout = result.stdout if isinstance(result.stdout, str) else ""
    return stdout.strip()


def process_executable(pid: int, *, ps_bin: str | None = None, runner=subprocess.run) -> str:
    """The basename of what `pid` is executing, via `ps -o comm=`.

    `comm` is the executable, not the argument vector — which is the whole
    point. macOS reports a full path here and Linux a bare name, so take the
    basename of either.
    """
    if pid is None or pid <= 0:
        return ""
    binary = ps_bin or os.environ.get("WOLTSPACE_PS_BIN", "ps")
    try:
        result = runner(
            [binary, "-o", "comm=", "-p", str(pid)],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (subprocess.SubprocessError, OSError):
        return ""
    stdout = result.stdout if isinstance(result.stdout, str) else ""
    return os.path.basename(stdout.strip())


def is_cloudflared(pid: int, *, ps_bin: str | None = None, runner=subprocess.run) -> bool:
    """Whether `pid` is alive *and* the program it runs is cloudflared.

    A pid recorded in state is not evidence that the thing it named is still
    there — pids are recycled hard and fast across a reboot. Nor is the word
    "cloudflared" appearing somewhere in a command line: `tail -f
    something-cloudflared.log` contains it, and this helper's own log files are
    named `*-cloudflared.log`, so that collision is ordinary rather than
    contrived. Identity is the executable, matched whole.
    """
    if not _is_pid_alive(pid):
        return False
    return process_executable(pid, ps_bin=ps_bin, runner=runner) == CLOUDFLARED_NEEDLE


def stop_cloudflared(pid: int, *, ps_bin: str | None = None, runner=subprocess.run) -> bool:
    """Stop a cloudflared process by PID. Returns True if it was signalled.

    Validates at the point of the kill, not only at whatever decided to call
    this. A caller acting on stale state would otherwise SIGTERM whichever
    innocent process inherited the number.
    """
    if not is_cloudflared(pid, ps_bin=ps_bin, runner=runner):
        return False
    try:
        os.kill(pid, signal.SIGTERM)
        return True
    except OSError:
        return False


def start_named_tunnel(
    token: str, host_header: str | None = None, log_path: str | None = None
) -> dict:
    """Start a named cloudflared tunnel with a pre-configured token.

    Args:
        token: tunnel token from Cloudflare
        host_header: value for --http-host-header (None to skip)
        log_path: reuse this log (truncated) instead of a new temp file

    Returns:
        {"pid": int, "log_file": str}

    Raises:
        RuntimeError: if tunnel fails to start
    """
    _refuse_in_test()
    log_file = tempfile.mktemp(suffix="-cloudflared.log")
    if log_path:
        log_file = log_path
    # The token goes in TUNNEL_TOKEN, never argv: every user on the machine
    # can read any process's command line (ps), but not its environment.
    cmd = ["cloudflared", "tunnel", "run"]
    if host_header:
        cmd += ["--http-host-header", host_header]

    with open(log_file, "w", opener=_private) as lf:
        proc = subprocess.Popen(
            cmd,
            env={**os.environ, "TUNNEL_TOKEN": token},
            stdout=lf,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    # Give it a moment — check it didn't crash immediately
    time.sleep(2)
    if proc.poll() is not None:
        raise RuntimeError(f"cloudflared exited with code {proc.returncode}")

    return {"pid": proc.pid, "log_file": log_file}


def _is_pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except (OSError, TypeError):
        return False
