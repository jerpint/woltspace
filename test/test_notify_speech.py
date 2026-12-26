"""The speech client: text in, an audio file out, and a clear word when it cannot."""

import errno
import json
import os
import stat
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "container"))

from server import speech
from server.speech import SPEECH_TIMEOUT, SpeechError, synthesize

KEY = "sk-test-key-0123456789"
OGG = b"OggS" + b"\x00" * 60
MP3 = b"ID3" + b"\x00" * 60
SETTINGS = {"api_key": KEY, "model": "gpt-4o-mini-tts", "voice": "alloy"}


class _Service:
    """The speech endpoint behind a real httpx.AsyncClient on a MockTransport."""

    def __init__(self, monkeypatch, answer=None, error=None):
        self.requests, self.stream_kwargs = [], []
        service = self

        def handler(request):
            service.requests.append(request)
            if error is not None:
                raise error
            if callable(answer):
                return answer()  # a fresh answer for every request, retries included
            if isinstance(answer, list):
                return answer.pop(0) if len(answer) > 1 else answer[0]
            return answer if answer is not None else httpx.Response(200, content=OGG)

        class Client(httpx.AsyncClient):
            def __init__(self, **kwargs):
                super().__init__(transport=httpx.MockTransport(handler), **kwargs)

            def stream(self, method, url, **kwargs):
                service.stream_kwargs.append(kwargs)
                return super().stream(method, url, **kwargs)

        monkeypatch.setattr(speech.httpx, "AsyncClient", Client)


class _CutShort(httpx.AsyncByteStream):
    """A body that starts as audio and then loses its connection."""

    async def __aiter__(self):
        yield OGG
        raise httpx.ReadError("connection lost")


class _NoRoom:
    """A file that opens and closes like any other and takes no byte."""

    def __init__(self, file, error):
        self._file, self._error = file, error

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self._file.close()

    def write(self, data):
        raise self._error


async def _failure(tmp_path, speech_format="opus") -> SpeechError:
    target = tmp_path / ("c" * 32)
    with pytest.raises(SpeechError) as error:
        await synthesize("hello", speech_format, target, **SETTINGS)
    assert not target.exists()
    assert KEY not in str(error.value)
    return error.value


@pytest.mark.asyncio
async def test_it_asks_for_the_text_in_the_format_and_writes_a_private_file(monkeypatch, tmp_path):
    service = _Service(monkeypatch)
    target = tmp_path / ("c" * 32)

    size = await synthesize("The build is green.", "opus", target, **SETTINGS)

    (request,) = service.requests
    assert request.method == "POST" and str(request.url) == speech.SPEECH_URL
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content) == {
        "model": "gpt-4o-mini-tts", "voice": "alloy",
        "input": "The build is green.", "response_format": "opus",
    }
    assert service.stream_kwargs[0]["timeout"] is SPEECH_TIMEOUT
    assert target.read_bytes() == OGG and size == len(OGG)
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


@pytest.mark.parametrize("instructions, extra", [(None, {}), ("Speak slowly.", {"instructions": "Speak slowly."})])
@pytest.mark.asyncio
async def test_instructions_are_sent_only_when_set(monkeypatch, tmp_path, instructions, extra):
    service = _Service(monkeypatch)

    await synthesize("hello", "opus", tmp_path / ("c" * 32), **SETTINGS, instructions=instructions)

    assert json.loads(service.requests[0].content) == {
        "model": "gpt-4o-mini-tts", "voice": "alloy", "input": "hello", "response_format": "opus",
    } | extra


@pytest.mark.parametrize("body", [MP3, b"\xff\xfb\x90\x00" + b"\x00" * 60])
@pytest.mark.asyncio
async def test_mp3_is_recognised_by_its_tag_or_its_frame_sync(monkeypatch, tmp_path, body):
    _Service(monkeypatch, httpx.Response(200, content=body))
    target = tmp_path / ("c" * 32)

    assert await synthesize("hello", "mp3", target, **SETTINGS) == len(body)
    assert target.read_bytes() == body


@pytest.mark.asyncio
async def test_a_refused_key_says_which_key_and_never_shows_it(monkeypatch, tmp_path):
    _Service(monkeypatch, httpx.Response(401, json={
        "error": {"message": f"Incorrect API key provided: {KEY}"},
    }))

    error = await _failure(tmp_path)

    assert error.reason == "speech_failed"
    assert str(error) == (
        "the speech service refused OPENAI_API_KEY (HTTP 401); "
        "check the key in the lodge's .env"
    )


@pytest.mark.asyncio
async def test_a_quota_error_carries_the_service_s_own_words(monkeypatch, tmp_path):
    _Service(monkeypatch, httpx.Response(429, json={
        "error": {"message": "You exceeded your current quota, please check your plan."},
    }))

    error = await _failure(tmp_path)

    assert str(error) == (
        "the speech service answered HTTP 429: "
        "You exceeded your current quota, please check your plan."
    )


@pytest.mark.asyncio
async def test_an_error_that_echoes_the_key_is_redacted_and_bounded(monkeypatch, tmp_path):
    _Service(monkeypatch, httpx.Response(400, json={
        "error": {"message": f"bad request with {KEY} " + "x" * 500},
    }))

    error = await _failure(tmp_path)

    assert "<redacted>" in str(error)
    assert len(str(error)) <= len("the speech service answered HTTP 400: ") + 200


@pytest.mark.asyncio
async def test_an_empty_key_leaves_the_service_s_words_as_they_are(monkeypatch, tmp_path):
    _Service(monkeypatch, httpx.Response(429, json={"error": {"message": "slow down"}}))
    target = tmp_path / ("c" * 32)

    with pytest.raises(SpeechError) as error:
        await synthesize("hello", "opus", target, api_key="", model="m", voice="v")

    assert str(error.value) == "the speech service answered HTTP 429: slow down"


@pytest.mark.parametrize("answer", [
    httpx.Response(500, text="<html>bad gateway</html>"),
    httpx.Response(503, json={"unexpected": True}),
    httpx.Response(500, json={"error": {"message": 7}}),
])
@pytest.mark.asyncio
async def test_a_failure_without_words_names_the_status(monkeypatch, tmp_path, answer):
    _Service(monkeypatch, answer)

    error = await _failure(tmp_path)

    assert str(error) == f"the speech service answered HTTP {answer.status_code}"


@pytest.mark.parametrize("body", [b"", b'{"error": "nope"}', b"<html>login</html>", MP3])
@pytest.mark.asyncio
async def test_an_ok_answer_that_is_not_the_audio_asked_for_is_a_failure(monkeypatch, tmp_path, body):
    _Service(monkeypatch, httpx.Response(200, content=body))

    error = await _failure(tmp_path, "opus")

    assert str(error) == "the speech service returned no audio"


@pytest.mark.asyncio
async def test_a_network_failure_names_its_kind(monkeypatch, tmp_path):
    _Service(monkeypatch, error=httpx.ConnectError("no route"))

    error = await _failure(tmp_path)

    assert str(error) == "could not reach the speech service: ConnectError"


@pytest.mark.asyncio
async def test_a_download_cut_short_leaves_no_file(monkeypatch, tmp_path):
    service = _Service(monkeypatch, lambda: httpx.Response(200, stream=_CutShort()))

    error = await _failure(tmp_path)

    assert str(error) == "could not reach the speech service: ReadError"
    assert len(service.requests) == 2  # tried once more before giving up


@pytest.mark.parametrize("build, words", [
    (lambda path: OSError(errno.ENOSPC, "No space left on device", path), "no space left on device"),
    (lambda path: OSError(), "OSError"),
], ids=["with-a-reason", "without-one"])
@pytest.mark.asyncio
async def test_a_write_failure_is_the_lodge_s_own_error_without_the_path(
    monkeypatch, tmp_path, build, words,
):
    _Service(monkeypatch)
    target = tmp_path / ("c" * 32)
    fdopen = os.fdopen
    monkeypatch.setattr(
        speech.os, "fdopen",
        lambda descriptor, *args: _NoRoom(fdopen(descriptor, *args), build(str(target))),
    )

    with pytest.raises(RuntimeError) as error:
        await synthesize("hello", "opus", target, **SETTINGS)

    assert not isinstance(error.value, SpeechError)      # the route answers 500, not 502
    assert str(error.value) == f"could not write the spoken audio: {words}"
    assert not target.exists()


@pytest.mark.asyncio
async def test_a_file_already_at_the_target_is_refused_and_left_alone(monkeypatch, tmp_path):
    _Service(monkeypatch)
    target = tmp_path / ("c" * 32)
    target.write_bytes(b"another entry")

    with pytest.raises(RuntimeError) as error:
        await synthesize("hello", "opus", target, **SETTINGS)

    assert str(error.value) == "could not write the spoken audio: file exists"
    assert target.read_bytes() == b"another entry"


@pytest.mark.asyncio
async def test_an_unknown_format_is_refused_without_a_request(monkeypatch, tmp_path):
    service = _Service(monkeypatch)

    error = await _failure(tmp_path, "wav")

    assert str(error) == "unknown speech format: wav"
    assert service.requests == []


@pytest.mark.asyncio
async def test_a_stalled_request_is_tried_once_more(monkeypatch, tmp_path):
    """The service stalls now and then (a ReadTimeout), and works on the next try."""
    calls = []

    def answer():
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("stalled")
        return httpx.Response(200, content=OGG)

    service = _Service(monkeypatch, answer)
    target = tmp_path / ("c" * 32)

    assert await synthesize("hello", "opus", target, **SETTINGS) == len(OGG)
    assert target.read_bytes() == OGG
    assert len(service.requests) == 2


@pytest.mark.asyncio
async def test_a_server_error_is_retried(monkeypatch, tmp_path):
    service = _Service(monkeypatch, [httpx.Response(503), httpx.Response(200, content=OGG)])
    assert await synthesize("hello", "opus", tmp_path / ("a" * 32), **SETTINGS) == len(OGG)
    assert len(service.requests) == 2


@pytest.mark.asyncio
async def test_a_refusal_is_not_retried(monkeypatch, tmp_path):
    service = _Service(monkeypatch, lambda: httpx.Response(429))
    await _failure(tmp_path)
    assert len(service.requests) == 1


def test_two_read_waits_stay_under_a_two_minute_caller():
    """Only the read waits: connecting and sending have their own limits, so this
    is no bound on the whole call."""
    timeout = speech.SPEECH_TIMEOUT
    assert (timeout.connect, timeout.write, timeout.pool, timeout.read, speech.SPEECH_ATTEMPTS) == (
        30.0, 30.0, 30.0, 50.0, 2)
    assert timeout.read * speech.SPEECH_ATTEMPTS < 120


def test_a_slow_start_gets_more_than_thirty_seconds():
    """A long message on a busy service can take over 30 s before the first byte."""
    assert speech.SPEECH_TIMEOUT.read >= 50


@pytest.mark.asyncio
async def test_a_retry_after_partial_audio_writes_a_clean_file(monkeypatch, tmp_path):
    """The first try writes some audio and drops; the second must not trip over
    the leftover or append to it."""
    answers = [httpx.Response(200, stream=_CutShort()), httpx.Response(200, content=OGG + b"tail")]
    service = _Service(monkeypatch, lambda: answers.pop(0))
    target = tmp_path / ("c" * 32)

    assert await synthesize("hello", "opus", target, **SETTINGS) == len(OGG) + 4
    assert target.read_bytes() == OGG + b"tail"
    assert len(service.requests) == 2


def _make_pcm(duration_s: float = 0.5, sample_rate: int = 24000) -> bytes:
    import math
    import struct

    n = int(sample_rate * duration_s)
    return b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / sample_rate))) for i in range(n))


def _make_wav(pcm: bytes, sample_rate: int = 24000) -> bytes:
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buf.getvalue()


@pytest.mark.parametrize("kind", ["l16", "wav"])
@pytest.mark.asyncio
async def test_gemini_tts_encodes_pcm_and_wav_to_real_ogg_opus(monkeypatch, tmp_path, kind):
    import base64

    import av

    pcm = _make_pcm(0.5, 24000)
    raw, mime = (pcm, "audio/L16;codec=pcm;rate=24000") if kind == "l16" else (_make_wav(pcm, 24000), "audio/wav")
    body = json.dumps({
        "candidates": [{"content": {"parts": [{"inlineData": {
            "mimeType": mime,
            "data": base64.b64encode(raw).decode("ascii"),
        }}]}}],
    }).encode()
    service = _Service(monkeypatch, httpx.Response(200, content=body))
    target = tmp_path / (f"gem-{kind}-" + "a" * 24)
    size = await synthesize(
        "Hello from Gemini.", "opus", target,
        api_key="gem-secret-key", model="gemini-3.8-flash-tts", voice="Kore",
        url="https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash-tts:generateContent",
        key_env="GEMINI_API_KEY", api="gemini",
    )
    assert size == target.stat().st_size
    data = target.read_bytes()
    assert data.startswith(b"OggS")
    req = service.requests[0]
    assert req.headers["x-goog-api-key"] == "gem-secret-key"
    assert "authorization" not in req.headers and "key=" not in str(req.url)
    # Decode back and verify duration within 50 ms of 0.5 s
    with av.open(str(target)) as container:
        stream = container.streams.audio[0]
        total_samples = sum(frame.samples for frame in container.decode(stream))
        duration_s = total_samples / stream.sample_rate
    assert abs(duration_s - 0.5) < 0.05


@pytest.mark.asyncio
async def test_gemini_tts_opus_only_and_error_handling(monkeypatch, tmp_path):
    answers = [
        httpx.Response(400, json={
            "error": {"status": "INVALID_ARGUMENT", "message": "API key not valid. API_KEY_INVALID"},
        }),
        httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": "I cannot speak that"}]}}],
        }),
    ]
    service = _Service(monkeypatch, answers)
    target = tmp_path / ("e" * 32)
    with pytest.raises(SpeechError, match="opus only"):
        await synthesize("hi", "mp3", target, api_key="k", model="m", voice="Kore", api="gemini")
    assert service.requests == []

    # HTTP 400 API_KEY_INVALID names key_env and does not retry
    with pytest.raises(SpeechError) as err:
        await synthesize("hi", "opus", target, api_key="gem-k", model="m", voice="Kore",
                         key_env="GEMINI_API_KEY", api="gemini")
    assert "GEMINI_API_KEY" in str(err.value) and "gem-k" not in str(err.value)
    assert len(service.requests) == 1

    # 200 with text-only (no inlineData) is non-transient (no retry)
    with pytest.raises(SpeechError, match="returned no audio"):
        await synthesize("hi", "opus", target, api_key="gem-k", model="m", voice="Kore", api="gemini")
    assert len(service.requests) == 2


@pytest.mark.asyncio
async def test_gemini_tts_missing_av_is_speech_not_configured(monkeypatch, tmp_path):
    import base64
    import builtins

    pcm = _make_pcm(0.1, 24000)
    body = json.dumps({
        "candidates": [{"content": {"parts": [{"inlineData": {
            "mimeType": "audio/L16;rate=24000",
            "data": base64.b64encode(pcm).decode("ascii"),
        }}]}}],
    }).encode()
    _Service(monkeypatch, httpx.Response(200, content=body))
    real_import = builtins.__import__

    def no_av(name, *args, **kwargs):
        if name == "av":
            raise ImportError("no av")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_av)
    with pytest.raises(SpeechError, match="requires the av package") as err:
        await synthesize("hi", "opus", tmp_path / ("f" * 32), api_key="k", model="m", voice="Kore", api="gemini")
    assert err.value.reason == "speech_not_configured"


@pytest.mark.asyncio
async def test_gemini_read_timeout_is_not_retried(monkeypatch, tmp_path):
    service = _Service(monkeypatch, error=httpx.ReadTimeout("slow gemini"))
    with pytest.raises(SpeechError, match="ReadTimeout") as err:
        await synthesize("hi", "opus", tmp_path / ("g" * 32), api_key="k", model="m", voice="Kore", api="gemini")
    assert not err.value.transient
    assert len(service.requests) == 1


@pytest.mark.asyncio
async def test_openai_400_api_key_preserves_service_detail(monkeypatch, tmp_path):
    _Service(monkeypatch, httpx.Response(400, json={"error": {"message": "bad api key parameter"}}))
    with pytest.raises(SpeechError) as err:
        await synthesize("hi", "opus", tmp_path / ("h" * 32), **SETTINGS)
    assert str(err.value) == "the speech service answered HTTP 400: bad api key parameter"


def _make_stereo_wav() -> bytes:
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(b"\x00\x00\x00\x00" * 100)
    return buf.getvalue()


def _make_empty_wav() -> bytes:
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(b"")
    return buf.getvalue()


@pytest.mark.parametrize("raw, mime", [
    (b"RIFF\x24\x00\x00\x00WAVEfmt ", "audio/wav"),              # truncated WAV -> EOFError/wave.Error
    (_make_wav(_make_pcm(0.05, 24000))[:-1], "audio/wav"),       # odd-length WAV
    (b"\x00\x01\x02", "audio/L16;rate=24000"),                   # odd-length L16
    (_make_empty_wav(), "audio/wav"),                            # 0-frame WAV
    (_make_stereo_wav(), "audio/wav"),                           # non-mono WAV
    (b"\x00\x00" * 100, "audio/L16;rate=999999999999999999"),    # bad/oversized rate=
    (b"\x00\x00" * 100, "audio/L16;rate=44100"),                 # unsupported Opus rate
])
@pytest.mark.asyncio
async def test_gemini_malformed_audio_payloads_raise_speech_error(monkeypatch, tmp_path, raw, mime):
    import base64

    body = json.dumps({
        "candidates": [{"content": {"parts": [{"inlineData": {
            "mimeType": mime,
            "data": base64.b64encode(raw).decode("ascii"),
        }}]}}],
    }).encode()
    _Service(monkeypatch, httpx.Response(200, content=body))
    target = tmp_path / ("m" * 32)
    with pytest.raises(SpeechError) as err:
        await synthesize("hi", "opus", target, api_key="k", model="m", voice="Kore", api="gemini")
    assert err.value.reason == "speech_failed" and not err.value.transient
    assert not target.exists()


@pytest.mark.asyncio
async def test_gemini_deeply_nested_json_and_caps_and_av_error(monkeypatch, tmp_path):
    import base64

    import av

    # 1. Deeply nested JSON -> RecursionError -> SpeechError
    nested = b"[" * 2000 + b"]" * 2000
    with pytest.raises(SpeechError) as err:
        speech._parse_gemini_audio(nested)
    assert err.value.reason == "speech_failed"

    # 2. 32 MiB raw JSON cap
    monkeypatch.setattr(speech, "GEMINI_RESPONSE_MAX_BYTES", 32)
    _Service(monkeypatch, httpx.Response(200, content=b"x" * 64))
    with pytest.raises(SpeechError) as err:
        await synthesize("hi", "opus", tmp_path / ("n" * 32), api_key="k", model="m", voice="Kore", api="gemini")
    assert err.value.reason == "speech_too_large"

    # 3. max_bytes cap on encoded Ogg output
    pcm = _make_pcm(0.5, 24000)
    with pytest.raises(SpeechError) as err:
        speech._encode_pcm_to_ogg_opus(pcm, 24000, tmp_path / ("o" * 32), max_bytes=10)
    assert err.value.reason == "speech_too_large"

    # 4. av encoder error -> SpeechError("speech_failed")
    monkeypatch.setattr(av, "open", lambda *a, **k: (_ for _ in ()).throw(av.FFmpegError(1, "boom")))
    with pytest.raises(SpeechError) as err:
        speech._encode_pcm_to_ogg_opus(pcm, 24000, tmp_path / ("p" * 32), max_bytes=None)
    assert err.value.reason == "speech_failed"


@pytest.mark.parametrize("finish_reason", ["MAX_TOKENS", "SAFETY"])
@pytest.mark.asyncio
async def test_gemini_tts_rejects_cutoff_finish_reasons(monkeypatch, tmp_path, finish_reason):
    import base64

    pcm = _make_pcm(0.2, 24000)
    body = json.dumps({
        "candidates": [{
            "finishReason": finish_reason,
            "content": {"parts": [{"inlineData": {
                "mimeType": "audio/L16;rate=24000",
                "data": base64.b64encode(pcm).decode("ascii"),
            }}]},
        }],
    }).encode()
    service = _Service(monkeypatch, httpx.Response(200, content=body))
    target = tmp_path / (f"cutoff-{finish_reason}-" + "a" * 16)
    with pytest.raises(SpeechError, match="cut off") as err:
        await synthesize("hi", "opus", target, api_key="k", model="m", voice="Kore", api="gemini")
    assert err.value.reason == "speech_failed" and not err.value.transient
    assert len(service.requests) == 1
    assert not target.exists()


@pytest.mark.parametrize("finish_reason", ["STOP", None])
@pytest.mark.asyncio
async def test_gemini_tts_allows_stop_and_omitted_finish_reason(monkeypatch, tmp_path, finish_reason):
    import base64

    pcm = _make_pcm(0.2, 24000)
    cand = {"content": {"parts": [{"inlineData": {
        "mimeType": "audio/L16;rate=24000",
        "data": base64.b64encode(pcm).decode("ascii"),
    }}]}}
    if finish_reason is not None:
        cand["finishReason"] = finish_reason
    body = json.dumps({"candidates": [cand]}).encode()
    _Service(monkeypatch, httpx.Response(200, content=body))
    target = tmp_path / (f"ok-{finish_reason}-" + "b" * 16)
    size = await synthesize("hi", "opus", target, api_key="k", model="m", voice="Kore", api="gemini")
    assert size > 0 and target.read_bytes().startswith(b"OggS")


@pytest.mark.asyncio
async def test_gemini_tts_joins_multiple_audio_parts_and_validates_all_parts(monkeypatch, tmp_path):
    import base64

    import av

    pcm_2s = _make_pcm(2.0, 24000)
    b64_2s = base64.b64encode(pcm_2s).decode("ascii")
    body = json.dumps({
        "candidates": [{
            "finishReason": "STOP",
            "content": {"parts": [
                {"text": "internal", "thought": True},
                {"text": "non-audio note"},
                {"inlineData": {"mimeType": "audio/L16;rate=24000", "data": b64_2s}},
                {"inlineData": {"mimeType": "audio/L16;rate=24000", "data": b64_2s}},
            ]},
        }],
    }).encode()
    _Service(monkeypatch, httpx.Response(200, content=body))
    target = tmp_path / ("multi-" + "c" * 24)
    await synthesize("long message", "opus", target, api_key="k", model="m", voice="Kore", api="gemini")
    with av.open(str(target)) as container:
        stream = container.streams.audio[0]
        total_samples = sum(frame.samples for frame in container.decode(stream))
        duration_s = total_samples / stream.sample_rate
    assert abs(duration_s - 4.0) < 0.1

    # Mismatched sample rates across parts -> SpeechError("speech_failed")
    pcm_16k = _make_pcm(0.2, 16000)
    mismatch_body = json.dumps({
        "candidates": [{"content": {"parts": [
            {"inlineData": {"mimeType": "audio/L16;rate=24000", "data": base64.b64encode(_make_pcm(0.2, 24000)).decode("ascii")}},
            {"inlineData": {"mimeType": "audio/L16;rate=16000", "data": base64.b64encode(pcm_16k).decode("ascii")}},
        ]}}],
    }).encode()
    with pytest.raises(SpeechError) as err:
        speech._parse_gemini_audio(mismatch_body)
    assert err.value.reason == "speech_failed"

    # Malformed second part -> SpeechError("speech_failed")
    bad_second_body = json.dumps({
        "candidates": [{"content": {"parts": [
            {"inlineData": {"mimeType": "audio/L16;rate=24000", "data": base64.b64encode(_make_pcm(0.2, 24000)).decode("ascii")}},
            {"inlineData": {"mimeType": "audio/L16;rate=24000", "data": "!!!not-base64!!!"}},
        ]}}],
    }).encode()
    with pytest.raises(SpeechError) as err:
        speech._parse_gemini_audio(bad_second_body)
    assert err.value.reason == "speech_failed"


@pytest.mark.asyncio
async def test_gemini_5xx_retry_respects_timeout_budget(monkeypatch, tmp_path):
    import base64

    pcm = _make_pcm(0.2, 24000)
    ok_body = json.dumps({
        "candidates": [{"finishReason": "STOP", "content": {"parts": [{"inlineData": {
            "mimeType": "audio/L16;rate=24000",
            "data": base64.b64encode(pcm).decode("ascii"),
        }}]}}],
    }).encode()

    now = [1000.0]
    monkeypatch.setattr(speech.time, "monotonic", lambda: now[0])
    step_fn = [None]
    service = _Service(monkeypatch, lambda: step_fn[0]())

    # 1. Fast 503 -> attempt 2 runs with read <= 90.0 and succeeds
    answers1 = [httpx.Response(503, content=b""), httpx.Response(200, content=ok_body)]
    step_fn[0] = lambda: answers1.pop(0)
    target1 = tmp_path / ("budget-fast-" + "a" * 16)
    await synthesize("hi", "opus", target1, api_key="k", model="m", voice="Kore", api="gemini")
    assert len(service.requests) == 2
    assert service.stream_kwargs[0]["timeout"].read == 90.0
    assert service.stream_kwargs[1]["timeout"].read <= 90.0

    # 2. Slow attempt 1 (80 s elapsed) -> attempt 2 read timeout capped <= 30.0
    service.requests.clear()
    service.stream_kwargs.clear()
    now[0] = 2000.0
    answers2 = [httpx.Response(503, content=b""), httpx.Response(200, content=ok_body)]

    def slow_then_ok():
        resp = answers2.pop(0)
        if resp.status_code == 503:
            now[0] += 80.0
        return resp

    step_fn[0] = slow_then_ok
    target2 = tmp_path / ("budget-slow-" + "b" * 16)
    await synthesize("hi", "opus", target2, api_key="k", model="m", voice="Kore", api="gemini")
    assert len(service.requests) == 2
    assert service.stream_kwargs[1]["timeout"].read <= 30.0
    assert service.stream_kwargs[0]["timeout"].read + service.stream_kwargs[1]["timeout"].read <= 120.0

    # 3. Exhausted budget (110 s elapsed) -> attempt 2 skipped, 503 raised
    service.requests.clear()
    service.stream_kwargs.clear()
    now[0] = 3000.0

    def exhaust_budget():
        now[0] += 110.0
        return httpx.Response(503, content=b"")

    step_fn[0] = exhaust_budget
    target3 = tmp_path / ("budget-none-" + "c" * 16)
    with pytest.raises(SpeechError, match="HTTP 503"):
        await synthesize("hi", "opus", target3, api_key="k", model="m", voice="Kore", api="gemini")
    assert len(service.requests) == 1
    assert not target3.exists()
