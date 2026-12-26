"""Speech: text in, an audio file out. The one module that talks to the speech service.

The service is any OpenAI-style `/audio/speech` or Gemini `generateContent`
endpoint: `woltspace.json` `speech` (container/lib/speech_settings.py) picks it;
OpenAI when unset.
"""

import asyncio
import base64
import io
import json
import os
import re
import time
import wave
from pathlib import Path

import httpx

SPEECH_URL = "https://api.openai.com/v1/audio/speech"
# A healthy answer starts within seconds, but a long message on a busy service
# can take over 30 s to start; a stalled one is retried rather than waited on.
# Two tries' read waits (2 x 50 s) stay under a caller's two minutes; connecting
# and sending keep their own 30 s limits, so that is no bound on the whole call.
SPEECH_TIMEOUT = httpx.Timeout(30.0, read=50.0)
# Gemini TTS is unary generateContent: give long messages more read time so we
# do not time out and double-bill on retry, while staying bounded.
GEMINI_SPEECH_TIMEOUT = httpx.Timeout(30.0, read=90.0)
# Attempt 1 keeps 90 s read time for long unary messages; a 5xx/network retry
# uses only the remaining budget so two slow tries stay under a caller's two minutes.
GEMINI_SPEECH_BUDGET_SECONDS = 110.0
GEMINI_RESPONSE_MAX_BYTES = 32 * 1024 * 1024
_OPUS_SAMPLE_RATES = frozenset({8000, 12000, 16000, 24000, 48000})
_RATE_PARAM_RE = re.compile(r"(?:^|;\s*)rate=(\d+)(?:\s*;|$)", re.IGNORECASE)
SPEECH_ATTEMPTS = 2
DEFAULT_SPEECH_MODEL = "gpt-4o-mini-tts"
DEFAULT_SPEECH_VOICE = "alloy"
# For each format a sender may declare: the name the audio travels under, and its type.
SPEECH_FILES = {
    "opus": ("voice-note.ogg", "audio/ogg"),
    "mp3": ("voice-note.mp3", "audio/mpeg"),
}
_MAX_DETAIL_CHARS = 200


class SpeechError(RuntimeError):
    """The text could not be turned into audio. `reason` is machine-readable."""

    def __init__(self, reason: str, message: str, *, transient: bool = False):
        super().__init__(message)
        self.reason = reason
        # The service stalled or dropped the line; the same request may well work again.
        self.transient = transient


def write_failure(exc: OSError) -> RuntimeError:
    """The lodge could not keep the audio: its own fault, not the service's.

    The OS text names the lodge's paths, so the error carries the reason alone.
    """
    return RuntimeError(
        "could not write the spoken audio: "
        f"{exc.strerror.lower() if exc.strerror else type(exc).__name__}"
    )


def _is_audio(speech_format: str, head: bytes) -> bool:
    """Whether a body starts the way audio in this format does."""
    if speech_format == "opus":
        return head.startswith(b"OggS")
    # An MP3 opens with an ID3 tag, or goes straight to a frame: eleven set bits.
    return head.startswith(b"ID3") or (
        len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0
    )


def _refusal(status: int, body: bytes, api_key: str, key_env: str = "OPENAI_API_KEY", *, api: str = "speech") -> str:
    """What to say about an answer that is not 200, in the service's words if it has any."""
    if status == 401:
        if not key_env:
            return "the speech service asked for a key (HTTP 401); set key_env in woltspace.json speech"
        return (
            f"the speech service refused {key_env} (HTTP 401); "
            "check the key in the lodge's .env"
        )
    try:
        parsed = json.loads(body)
        err = parsed["error"]
        detail = err["message"]
    except (ValueError, KeyError, TypeError):
        parsed, detail = None, None
    if api == "gemini" and status == 400:
        raw_text = (detail if isinstance(detail, str) else "") + " " + json.dumps(parsed or {})
        if "api_key_invalid" in raw_text.lower() or "api key" in raw_text.lower():
            if not key_env:
                return "the speech service asked for a key (HTTP 400); set key_env in woltspace.json speech"
            return (
                f"the speech service refused {key_env} (HTTP 400); "
                "check the key in the lodge's .env"
            )
    if not isinstance(detail, str) or not detail.strip():
        return f"the speech service answered HTTP {status}"
    if api_key:
        # A service may quote the key it was given back in its complaint.
        detail = detail.replace(api_key, "<redacted>")
    detail = " ".join(detail.split())[:_MAX_DETAIL_CHARS]
    return f"the speech service answered HTTP {status}: {detail}"


def _extract_pcm(raw: bytes, mime_type: str) -> tuple[bytes, int]:
    """Extract raw 16-bit LE mono PCM and sample rate from Gemini audio bytes (never via FFmpeg)."""
    mime_lower = mime_type.strip().lower()
    if mime_lower.startswith("audio/wav") or (len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WAVE"):
        try:
            with wave.open(io.BytesIO(raw), "rb") as wf:
                if (
                    wf.getnchannels() != 1
                    or wf.getsampwidth() != 2
                    or wf.getframerate() not in _OPUS_SAMPLE_RATES
                    or wf.getnframes() <= 0
                ):
                    raise SpeechError("speech_failed", "the speech service returned unsupported audio")
                pcm = wf.readframes(wf.getnframes())
                if not pcm or len(pcm) % 2 != 0:
                    raise SpeechError("speech_failed", "the speech service returned unsupported audio")
                return pcm, wf.getframerate()
        except (wave.Error, EOFError, ValueError):
            raise SpeechError("speech_failed", "the speech service returned unsupported audio") from None
    if mime_lower.startswith("audio/l16") or mime_lower.startswith("audio/pcm"):
        match = _RATE_PARAM_RE.search(mime_lower)
        try:
            rate = int(match.group(1)) if match else 24000
        except ValueError:
            raise SpeechError("speech_failed", "the speech service returned unsupported audio") from None
        if rate not in _OPUS_SAMPLE_RATES or not raw or len(raw) % 2 != 0:
            raise SpeechError("speech_failed", "the speech service returned unsupported audio")
        return raw, rate
    raise SpeechError("speech_failed", "the speech service returned unsupported audio")


def _parse_gemini_audio(body: bytes) -> tuple[bytes, int]:
    """Extract (pcm, sample_rate) from a Gemini generateContent JSON response."""
    try:
        payload = json.loads(body)
        candidates = payload["candidates"]
        if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
            raise TypeError("candidates")
        cand = candidates[0]
    except (ValueError, KeyError, IndexError, TypeError, RecursionError):
        raise SpeechError("speech_failed", "the speech service returned no audio") from None
    if cand.get("finishReason") not in ("STOP", None):
        raise SpeechError("speech_failed", "the speech service cut off the audio")
    content = cand.get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        raise SpeechError("speech_failed", "the speech service returned no audio")
    pcm_chunks: list[bytes] = []
    sample_rate: int | None = None
    for part in parts:
        if not isinstance(part, dict) or part.get("thought"):
            continue
        inline = part.get("inlineData") if part.get("inlineData") is not None else part.get("inline_data")
        if inline is None:
            continue
        if not isinstance(inline, dict) or not isinstance(inline.get("data"), str):
            raise SpeechError("speech_failed", "the speech service returned no audio")
        mime_type = inline.get("mimeType") if inline.get("mimeType") is not None else inline.get("mime_type")
        if not isinstance(mime_type, str):
            raise SpeechError("speech_failed", "the speech service returned no audio")
        try:
            raw = base64.b64decode(inline["data"], validate=True)
        except (ValueError, TypeError):
            raise SpeechError("speech_failed", "the speech service returned no audio") from None
        chunk_pcm, rate = _extract_pcm(raw, mime_type)
        if sample_rate is None:
            sample_rate = rate
        elif rate != sample_rate:
            raise SpeechError("speech_failed", "the speech service returned unsupported audio")
        pcm_chunks.append(chunk_pcm)
    if not pcm_chunks or sample_rate is None:
        raise SpeechError("speech_failed", "the speech service returned no audio")
    return b"".join(pcm_chunks), sample_rate


def _decode_and_encode_gemini(raw_body: bytes, target: Path, max_bytes: int | None, created_ref: list[bool]) -> int:
    """Parse Gemini JSON, extract PCM, and encode Ogg/Opus off the event loop."""
    pcm, sample_rate = _parse_gemini_audio(raw_body)
    return _encode_pcm_to_ogg_opus(pcm, sample_rate, target, max_bytes, created_ref)


def _encode_pcm_to_ogg_opus(
    pcm: bytes, sample_rate: int, target: Path, max_bytes: int | None, created_ref: list[bool] | None = None,
) -> int:
    """Encode raw 16-bit LE mono PCM into an Ogg/Opus file at `target` (lazy-imports av)."""
    try:
        import av
    except ImportError:
        raise SpeechError(
            "speech_not_configured",
            "gemini speech requires the av package; send the message as text",
        ) from None

    frame_size = sample_rate // 50  # exact 20 ms Opus frame
    buf = io.BytesIO()
    try:
        with av.open(buf, mode="w", format="ogg") as container:
            stream = container.add_stream("libopus", rate=sample_rate)
            stream.layout = "mono"
            fifo = av.AudioFifo()
            in_frame = av.AudioFrame(format="s16", layout="mono", samples=len(pcm) // 2)
            in_frame.sample_rate = sample_rate
            in_frame.planes[0].update(pcm)
            fifo.write(in_frame)
            pts = 0
            while fifo.samples >= frame_size:
                frame = fifo.read(frame_size, partial=False)
                frame.sample_rate = sample_rate
                frame.pts = pts
                pts += frame.samples
                for packet in stream.encode(frame):
                    container.mux(packet)
            if fifo.samples > 0:
                tail = fifo.read(partial=True)
                padded = bytes(tail.planes[0]) + b"\x00" * ((frame_size - tail.samples) * 2)
                frame = av.AudioFrame(format="s16", layout="mono", samples=frame_size)
                frame.sample_rate = sample_rate
                frame.planes[0].update(padded)
                frame.pts = pts
                for packet in stream.encode(frame):
                    container.mux(packet)
            for packet in stream.encode(None):
                container.mux(packet)
    except (av.FFmpegError, ValueError):
        raise SpeechError("speech_failed", "the speech service returned unusable audio") from None

    data = buf.getvalue()
    if max_bytes is not None and len(data) > max_bytes:
        raise SpeechError(
            "speech_too_large",
            f"the spoken audio is over {max_bytes} bytes; send a shorter message",
        )
    if not _is_audio("opus", data[:4]):
        raise SpeechError("speech_failed", "the speech service returned no audio")

    created, complete = False, False
    try:
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
        if created_ref is not None:
            created_ref[0] = True
        with os.fdopen(descriptor, "wb") as audio:
            audio.write(data)
        complete = True
        return len(data)
    except OSError as exc:
        raise write_failure(exc) from None
    finally:
        if created and not complete:
            Path(target).unlink(missing_ok=True)


async def synthesize(
    text: str, speech_format: str, target: Path, *, api_key: str, model: str, voice: str,
    max_bytes: int | None = None, url: str = SPEECH_URL, key_env: str = "OPENAI_API_KEY",
    local: bool = False, instructions: str | None = None, api: str = "speech",
) -> int:
    """Write `text`, spoken, to the new file `target`; return its size in bytes.

    A failure leaves no file behind, and a file already at `target` is left alone.
    `max_bytes` stops the download as soon as the audio outgrows what the
    sender can carry, instead of measuring it once it is all on disk.
    A stalled or dropped request is tried once more before it fails.
    `url` is the endpoint; an empty `api_key` sends no key header, and
    a `local` server (on this machine) is reached directly, never through a proxy.
    `instructions`, a hint on how to speak, goes in the request only when set.
    """
    deadline = time.monotonic() + GEMINI_SPEECH_BUDGET_SECONDS if api == "gemini" else None
    timeout_override: httpx.Timeout | None = None
    for attempt in range(1, SPEECH_ATTEMPTS + 1):
        try:
            return await _synthesize_once(
                text, speech_format, target, api_key=api_key, model=model, voice=voice,
                max_bytes=max_bytes, url=url, key_env=key_env, local=local,
                instructions=instructions, api=api, timeout_override=timeout_override,
            )
        except SpeechError as exc:
            if not exc.transient or attempt == SPEECH_ATTEMPTS:
                raise
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 1.0:
                    raise
                timeout_override = httpx.Timeout(
                    min(30.0, remaining), read=min(GEMINI_SPEECH_TIMEOUT.read, remaining),
                )
    raise AssertionError("unreachable")


async def _synthesize_once(
    text: str, speech_format: str, target: Path, *, api_key: str, model: str, voice: str,
    max_bytes: int | None = None, url: str = SPEECH_URL, key_env: str = "OPENAI_API_KEY",
    local: bool = False, instructions: str | None = None, api: str = "speech",
    timeout_override: httpx.Timeout | None = None,
) -> int:
    if speech_format not in SPEECH_FILES:
        raise SpeechError("speech_failed", f"unknown speech format: {speech_format}")
    if api == "gemini" and speech_format != "opus":
        raise SpeechError("speech_failed", f"gemini speech supports opus only, not {speech_format}")

    if api == "gemini":
        payload = {
            "contents": [{"parts": [{"text": text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
            },
        }
        headers = {"Accept-Encoding": "identity"}
        if api_key:
            headers["x-goog-api-key"] = api_key
        timeout = timeout_override or GEMINI_SPEECH_TIMEOUT
    else:
        payload = {
            "model": model, "voice": voice,
            "input": text, "response_format": speech_format,
        } | ({"instructions": instructions} if instructions else {})
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        timeout = SPEECH_TIMEOUT

    size, head, created, complete = 0, b"", False, False
    gemini_body: bytearray | None = bytearray() if api == "gemini" else None
    try:
        async with httpx.AsyncClient(follow_redirects=False, trust_env=not local) as client:
            async with client.stream(
                "POST", url, json=payload, headers=headers, timeout=timeout,
            ) as response:
                if response.status_code != 200:
                    raise SpeechError(
                        "speech_failed",
                        _refusal(response.status_code, await response.aread(), api_key, key_env, api=api),
                        transient=response.status_code >= 500,
                    )
                if api == "gemini":
                    if response.headers.get("content-encoding", "identity").strip().lower() not in ("", "identity"):
                        raise SpeechError("speech_failed", "the speech service returned no audio")
                    async for chunk in response.aiter_bytes():
                        if len(gemini_body) + len(chunk) > GEMINI_RESPONSE_MAX_BYTES:
                            raise SpeechError(
                                "speech_too_large",
                                "the spoken audio is too large; send a shorter message",
                            )
                        gemini_body += chunk
                else:
                    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    created = True
                    with os.fdopen(descriptor, "wb") as audio:
                        async for chunk in response.aiter_bytes():
                            size += len(chunk)
                            if max_bytes is not None and size > max_bytes:
                                raise SpeechError(
                                    "speech_too_large",
                                    f"the spoken audio is over {max_bytes} bytes; "
                                    "send a shorter message",
                                )
                            audio.write(chunk)
                            if len(head) < 4:
                                head = (head + chunk)[:4]
        if api == "gemini":
            raw_body = bytes(gemini_body)
            gemini_body = None
            created_ref = [False]
            try:
                return await asyncio.to_thread(_decode_and_encode_gemini, raw_body, target, max_bytes, created_ref)
            except BaseException:
                if created_ref[0]:
                    Path(target).unlink(missing_ok=True)
                raise
        # A 200 can still be an error page, or audio in another format.
        if not _is_audio(speech_format, head):
            raise SpeechError("speech_failed", "the speech service returned no audio")
        complete = True
        return size
    except httpx.TimeoutException as exc:
        raise SpeechError(
            "speech_failed", f"could not reach the speech service: {type(exc).__name__}",
            transient=api != "gemini",
        ) from None
    except httpx.HTTPError as exc:
        raise SpeechError(
            "speech_failed", f"could not reach the speech service: {type(exc).__name__}",
            transient=True,
        ) from None
    except OSError as exc:
        raise write_failure(exc) from None
    finally:
        if created and not complete:
            Path(target).unlink(missing_ok=True)
