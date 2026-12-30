"""The go-between that lets a second lodge be opened as an app of your own lodge. Stdlib only.

Your lodge forwards the app's address to 127.0.0.1:$PORT. The try lodge only takes changes from its own
address, so a request that comes from the app's address is renamed to it. Only addresses listed in the
`origins` file are renamed; a change from any other page is refused, so the try lodge's check still holds.
"""
import asyncio
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORT = int(os.environ.get("PORT", "4910"))
UPSTREAM_HOST = os.environ.get("UPSTREAM_HOST", "127.0.0.1")
UPSTREAM_PORT = int(os.environ.get("UPSTREAM_PORT", "7798"))
# the name the try lodge knows itself by (its WOLTSPACE_ALLOWED_HOSTS)
NAME = os.environ.get("UPSTREAM_NAME", f"localhost:{UPSTREAM_PORT}")
BODY_LIMIT = 64 * 1024 * 1024


def allowed():
    """Read each time, so an address added later needs no restart."""
    try:
        lines = (HERE / "origins").read_text().split()
    except OSError:
        return set()
    return {line.rstrip("/").lower() for line in lines}


def refuse(writer, status, why):
    body = why.encode()
    writer.write(f"HTTP/1.1 {status}\r\nContent-Type: text/plain\r\nContent-Length: {len(body)}\r\n"
                 "Connection: close\r\n\r\n".encode() + body)
    writer.close()


async def pipe(reader, writer):
    try:
        while chunk := await reader.read(65536):
            writer.write(chunk)
            await writer.drain()
    except OSError:
        pass
    finally:
        writer.close()


async def text_frames_only(reader, writer):
    """The try lodge's WebSocket frames, without the binary ones: a lodge's app proxy passes text only,
    and drops the whole connection at the first binary frame (the terminal's scrollbar sends those)."""
    keeping = True
    try:
        while True:
            head = await reader.readexactly(2)
            opcode, length = head[0] & 0x0F, head[1] & 0x7F
            extra = b""
            if length >= 126:
                extra = await reader.readexactly(2 if length == 126 else 8)
                length = int.from_bytes(extra, "big")
            if length > BODY_LIMIT or head[1] & 0x80:
                break
            payload = await reader.readexactly(length)
            if opcode in (1, 2):
                keeping = opcode == 1
            if opcode >= 8 or keeping:  # control frames always pass; continuations follow their first frame
                writer.write(head + extra + payload)
                await writer.drain()
    except (OSError, asyncio.IncompleteReadError):
        pass
    finally:
        writer.close()


async def serve(reader, writer):
    try:
        data = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 60)
        lines = data.decode("latin-1").split("\r\n")
        request = lines[0]
        headers = [tuple(part.strip() for part in line.split(":", 1)) for line in lines[1:] if ":" in line]
        names = {name.lower(): value for name, value in headers}
        upgrade = names.get("upgrade", "").lower() == "websocket"
        origin = names.get("origin", "").lower()
        # Renaming the Host would undo the try lodge's own check of it (a page on a name that was
        # pointed at this computer), so only names that are really this app's get through.
        known = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"} | {o.partition("://")[2] for o in allowed()}
        if names.get("host", "").lower() not in known:
            print("refused: unknown host:", names.get("host", "")[:200], flush=True)
            return refuse(writer, "403 Forbidden", "This address is not listed in the try app's `origins` file.")
        if origin and origin not in allowed():
            print("refused: origin not listed in `origins`:", origin[:200], flush=True)
            return refuse(writer, "403 Forbidden", "This address is not listed in the try app's `origins` file.")
        if "transfer-encoding" in names:
            return refuse(writer, "411 Length Required", "length required")
        length = int(names.get("content-length", "0"))
        if not 0 <= length <= BODY_LIMIT:
            return refuse(writer, "413 Content Too Large", "too large")
        drop = {"host", "origin", "sec-websocket-extensions"} | (set() if upgrade else {"connection", "keep-alive"})
        headers = [h for h in headers if h[0].lower() not in drop]
        headers.append(("Host", NAME))
        if origin:
            headers.append(("Origin", f"http://{NAME}"))
        if not upgrade:
            headers.append(("Connection", "close"))  # one request a connection, so each one is checked
        try:
            up_reader, up_writer = await asyncio.open_connection(UPSTREAM_HOST, UPSTREAM_PORT)
        except OSError:
            return refuse(writer, "502 Bad Gateway", "The try lodge is not running yet. Give it a minute.")
        up_writer.write((request + "\r\n" + "".join(f"{n}: {v}\r\n" for n, v in headers) + "\r\n").encode("latin-1"))
        if upgrade:
            status = await up_reader.readuntil(b"\r\n\r\n")
            writer.write(status)
            if status.split(b" ", 2)[1] != b"101":
                up_writer.close()
                return writer.close()
            await asyncio.gather(pipe(reader, up_writer), text_frames_only(up_reader, writer))
        else:
            if length:
                up_writer.write(await reader.readexactly(length))
            await up_writer.drain()
            await pipe(up_reader, writer)
            up_writer.close()
    except (OSError, ValueError, IndexError, asyncio.IncompleteReadError, asyncio.LimitOverrunError,
            asyncio.TimeoutError):
        writer.close()


async def main():
    server = await asyncio.start_server(serve, "127.0.0.1", PORT, limit=64 * 1024)
    print(f"try app on 127.0.0.1:{PORT} -> {UPSTREAM_HOST}:{UPSTREAM_PORT}", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
