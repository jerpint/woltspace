"""Browser boundary and bounded input for Lodge page attachments."""

import base64
import binascii
import json
import re
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

PHOTO_BYTES = 15_000_000
VOICE_BYTES = 20_000_000
VIDEO_BYTES = 20_000_000
NOTE_BYTES = 3_000
ANSWER_BYTES = 4_096
PAGE_CHARS = 512
SUBMISSION_ID = re.compile(r"[0-9a-f]{32}")
QUESTION_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def require_origin(request: Request, expected: str) -> None:
    # The Lodge middleware also checks the request host. A missing Origin is
    # permitted for ordinary text clients but never for these browser routes.
    if (request.headers.getlist("origin") != [expected]
            or request.headers.get("sec-fetch-site", "").lower() == "cross-site"):
        raise HTTPException(403, "same-origin request required")


def require_id(value: str) -> None:
    if not SUBMISSION_ID.fullmatch(value):
        raise HTTPException(404, "submission not found")


def read_note(request: Request) -> str:
    values = request.headers.getlist("x-wolt-note")
    if not values:
        return ""
    if len(values) != 1 or len(values[0]) > NOTE_BYTES * 6 + 2:
        raise HTTPException(400, "invalid note")
    try:
        note = json.loads(values[0])
        if isinstance(note, str) and len(note.encode("utf-8")) <= NOTE_BYTES:
            return note
    except (ValueError, RecursionError):
        pass
    raise HTTPException(400, "invalid note")


def _one(request: Request, name: str) -> str | None:
    values = request.headers.getlist(name)
    if len(values) > 1:
        raise HTTPException(400, f"invalid {name}")
    return values[0] if values else None


def read_context(request: Request, origin: str) -> dict | None:
    """The page's question ID and answer. Both are client claims, like the page path.

    The answer is base64 of UTF-8 so 4 KB of any text fits well under the header limit.
    The page path is the same-origin Referer path, recorded only as a claim.
    """
    question = _one(request, "x-wolt-question")
    answer = _one(request, "x-wolt-answer")
    if question is None:
        if answer is not None:
            raise HTTPException(400, "answer needs a question ID")
        return None
    if not QUESTION_ID.fullmatch(question):
        raise HTTPException(400, "invalid question ID")
    if request.headers.getlist("x-wolt-note"):
        raise HTTPException(400, "send the answer field, not a note")
    text = ""
    if answer is not None:
        if len(answer) > (ANSWER_BYTES + 2) // 3 * 4:
            raise HTTPException(400, "invalid answer")
        try:
            text = base64.b64decode(answer, validate=True).decode("utf-8")
        except (binascii.Error, ValueError):
            raise HTTPException(400, "invalid answer") from None
        if len(text.encode("utf-8")) > ANSWER_BYTES:
            raise HTTPException(400, "invalid answer")
    return {"question": question, "answer": text, "page": page_path(request, origin)}


def page_path(request: Request, origin: str) -> str:
    """The same-origin Referer path without its query: a client claim, never checked."""
    referer = urlsplit(request.headers.get("referer", ""))
    if (f"{referer.scheme}://{referer.netloc}" == origin and referer.path.isprintable()
            and len(referer.path) <= PAGE_CHARS):
        return referer.path
    return ""


async def read_media(request: Request, kind: str) -> bytearray:
    maximum = {"photo": PHOTO_BYTES, "voice": VOICE_BYTES, "video": VIDEO_BYTES}.get(kind)
    if maximum is None:
        raise HTTPException(404, "media kind not found")
    body = bytearray()
    async for chunk in request.stream():
        if len(chunk) > maximum - len(body):
            raise HTTPException(413, "attachment too large")
        body.extend(chunk)
    if not body:
        raise HTTPException(400, "empty attachment")
    return body
