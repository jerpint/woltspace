"""Serves the built app and keeps what people save. Python's own library, nothing to install.

GET  /api/data   what the app shows, and what was saved: {"title", "sections", "saved": {id: text}}
POST /api/save   {"id": "...", "text": "..."}
"""
import argparse
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
KINDS = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".png": "image/png",
         ".svg": "image/svg+xml", ".woff2": "font/woff2"}
MAX_TEXT = 20_000
LOCK = Lock()
SAVED = ROOT / "data" / "saved.json"


def content() -> dict:
    return json.loads((ROOT / "content.json").read_text(encoding="utf-8"))


def saved() -> dict:
    return json.loads(SAVED.read_text(encoding="utf-8")) if SAVED.exists() else {}


def save(item: str, text: str) -> None:
    with LOCK:
        data = saved()
        data[item] = text
        SAVED.parent.mkdir(parents=True, exist_ok=True)
        fresh = SAVED.with_suffix(".tmp")
        fresh.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(fresh, SAVED)  # whole or not at all


class App(BaseHTTPRequestHandler):
    def answer(self, code: int, body: bytes | dict, kind: str = "application/json") -> None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        for name, value in (("Content-Type", kind), ("Content-Length", str(len(data))),
                            ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/data":
            return self.answer(200, {**content(), "saved": saved()})
        # Only files the build made can be served, whatever the address says.
        built = {"/" + p.relative_to(DIST).as_posix(): p for p in DIST.rglob("*") if p.is_file()}
        if path not in built and (path.startswith(("/api/", "/__woltspace/")) or re.search(r"\.\w+$", path)):
            return self.answer(404, {"error": "not found"})
        file = built.get(path) or built.get("/index.html")  # any other address is a page of the app
        if not file:
            return self.answer(503, b"Not built yet: cd web && npm ci && npm run build", "text/plain")
        self.answer(200, file.read_bytes(), KINDS.get(file.suffix, "application/octet-stream"))

    def do_POST(self):
        # JSON only: another website can't send that here without asking first, and this server never says yes.
        if self.path != "/api/save" or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self.answer(400, {"error": "bad request"})
        try:
            size = int(self.headers.get("Content-Length", ""))
            if not 0 < size <= MAX_TEXT * 6 + 1000:
                return self.answer(413, {"error": "too long"})
            data = json.loads(self.rfile.read(size))
            item, text = data["id"], data["text"]
        except (ValueError, KeyError, TypeError):
            return self.answer(400, {"error": "bad request"})
        if not isinstance(text, str) or len(text) > MAX_TEXT:
            return self.answer(400, {"error": "too long"})
        if item not in [i["id"] for s in content()["sections"] for i in s["items"]]:
            return self.answer(400, {"error": "unknown item"})
        save(item, text)
        self.answer(200, {"ok": True})

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--port", type=int, required=True)
    args.add_argument("--data", type=Path, default=SAVED.parent, help="where saved.json is kept")
    args = args.parse_args()
    SAVED = args.data / "saved.json"
    ThreadingHTTPServer(("127.0.0.1", args.port), App).serve_forever()
