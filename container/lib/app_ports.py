"""Durable lodge-local assignments for HTTP apps."""
import errno
import os
import socket
from contextlib import closing
from itertools import chain

import lodge_db


def reserved_ports():
    configured = os.environ.get("WOLTSPACE_PORT") or os.environ.get("PORT", "")
    ports = {3001, 7777}
    if configured.isdecimal():
        ports.add(int(configured))
    return ports


def available(port):
    for family, host in ((socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as sock:
                sock.bind((host, port))
        except OSError as exc:
            if family == socket.AF_INET6 and exc.errno in (errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL):
                continue
            if exc.errno in (errno.EADDRINUSE, errno.EACCES):
                return False
            raise
    return True


def assignments(root):
    with closing(lodge_db.connect(root)) as conn:
        return dict(conn.execute("SELECT name, port FROM app_ports"))


def reserve(root, name, preferred=None, *, exact=False):
    if preferred is not None and (type(preferred) is not int or not 1024 <= preferred <= 65535):
        raise ValueError("Preferred port must be an integer between 1024 and 65535")
    if exact and preferred is None:
        raise ValueError("Reassignment requires a port")
    saved = assignments(root)
    if name in saved and not exact:
        return saved[name]
    candidates = (preferred,) if exact else chain((preferred,), range(4000, 6000))
    taken = set(saved.values())
    reserved = reserved_ports()
    for port in candidates:
        if port is None or port in reserved or (port in taken and saved.get(name) != port):
            continue
        if not available(port):
            continue
        with lodge_db.write(root) as conn:
            existing = conn.execute("SELECT port FROM app_ports WHERE name=?", (name,)).fetchone()
            if existing and not exact:
                return existing[0]
            if not exact and conn.execute("SELECT 1 FROM app_port_claims WHERE name=?", (name,)).fetchone():
                raise RuntimeError(f"Resolve the historical port conflict for {name} before starting")
            if conn.execute("SELECT 1 FROM app_port_claims WHERE port=? AND name!=?", (port, name)).fetchone():
                continue
            if conn.execute("SELECT 1 FROM app_ports WHERE port=? AND name!=?", (port, name)).fetchone():
                continue
            conn.execute("INSERT INTO app_ports VALUES (?,?) ON CONFLICT(name) DO UPDATE SET port=excluded.port",
                         (name, port))
            conn.execute("DELETE FROM app_port_claims WHERE name=?", (name,))
            return port
    raise RuntimeError(f"Port {preferred} unavailable for {name}" if exact else f"No available port for {name}")
