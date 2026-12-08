"""Lodge page attachments with dummy recipients and no provider traffic."""

import asyncio
import io
import json
import os
import stat
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import httpx
import lodge_db
import pytest
from starlette.testclient import TestClient

from server import app as server_app
from server import config, page_media
from woltspace.backup import create_backup, restore_backup, scan_tree

ORIGIN = "http://localhost:8878"
HEADERS = {"Origin": ORIGIN}
ID = "01" * 16
SANDBOX_COMMAND = page_media._sandbox_command


@lru_cache(maxsize=1)
def synthetic_voice():
    import av

    output = io.BytesIO()
    with av.open(output, "w", format="ogg") as recording:
        audio = recording.add_stream("libopus", rate=48000)
        audio.layout = "mono"
        for _ in range(2):
            frame = av.AudioFrame(format="s16", layout="mono", samples=960)
            frame.sample_rate = 48000
            frame.planes[0].update(bytes(frame.planes[0].buffer_size))
            recording.mux(audio.encode(frame))
        recording.mux(audio.encode(None))
    return output.getvalue()


def worker_command(worker, _root, destination, kind):
    command = [sys.executable, "-I", str(worker), kind]
    if destination is not None:
        command.append(str(destination))
    return command


# Lodge settings and credentials a test run may inherit from the shell.
# Read at run time, they would change what the tests see:
# a provider key enables transcription, an age recipient encrypts backups. Every
# WOLTSPACE_* goes; module paths the app read at import are patched per fixture.
INHERITED_EXACT = {"WOLTS_DIR", "OPENAI_API_KEY"}


def clear_inherited(monkeypatch, root):
    for name in list(os.environ):
        if name in INHERITED_EXACT or name.endswith("_API_KEY") or name.startswith("WOLTSPACE_"):
            monkeypatch.delenv(name)
    # Explicit dummy data roots, never a default lodge under the user's home.
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(root))
    monkeypatch.setenv("WOLTS_DIR", str(root))


@pytest.fixture(autouse=True)
def no_inherited_lodge_settings(tmp_path, monkeypatch):
    clear_inherited(monkeypatch, tmp_path)


@pytest.fixture
def lodge(tmp_path, monkeypatch):
    (tmp_path / "woltspace.json").write_text('{"inbox":{"enabled":true}}')
    monkeypatch.setattr(page_media, "_sandbox_command", worker_command)
    for name in ("pal", "nunu"):
        (tmp_path / name / "wolt").mkdir(parents=True)
        (tmp_path / name / "wolt" / "wolt.json").write_text("{}")
    wake = []
    monkeypatch.setattr(server_app, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(config, "WOLT_DIR", tmp_path)
    monkeypatch.setattr(page_media.inbox_wake, "notify_admitted", lambda _, status: wake.append(status))
    monkeypatch.setattr(page_media.stt, "transcribe",
                        lambda *args: pytest.fail("unexpected transcription request"))
    return TestClient(server_app.app, base_url=ORIGIN), tmp_path, wake


def send(client, action, *, name="pal", key=ID, **kwargs):
    return client.post(f"/wolts/{name}/media/{key}/{action}", **kwargs)


def rows(root):
    with lodge_db.connect(root, readonly=True) as conn:
        return [tuple(row) for row in conn.execute(
            "SELECT b.wolt, m.key, m.sender_name, m.body FROM inbox_messages m"
            " JOIN inbox_mailboxes b ON m.mailbox=b.id ORDER BY m.seq"
        )]


def picture(fmt="PNG"):
    from PIL import Image

    with io.BytesIO() as buffer:
        image = Image.new("RGBA" if fmt == "PNG" else "RGB", (8, 5), "red")
        exif = image.getexif()
        exif[274] = 6
        exif[315] = "metadata marker"
        image.save(buffer, format=fmt, exif=exif)
        return buffer.getvalue()


@pytest.mark.parametrize("headers", [
    {}, {"Origin": "http://127.0.0.1:8878"}, {"Origin": "https://localhost:8878"},
    HEADERS | {"Sec-Fetch-Site": "cross-site"},
])
@pytest.mark.parametrize("action", ["photo", "status", "retry"])
def test_origin_refusal_has_no_side_effect(lodge, headers, action):
    client, root, wake = lodge

    def body():
        pytest.fail("refused request read the upload")
        yield b"unreachable"

    assert send(client, action, headers=headers, content=body()).status_code == 403
    assert not (root / ".space").exists()
    assert wake == []


def test_exact_target_validation_and_stream_cap(lodge, monkeypatch):
    client, root, wake = lodge
    assert send(client, "photo", name="p%21al", headers=HEADERS).status_code == 404
    assert send(client, "photo", headers=HEADERS, key="bad").status_code == 404
    assert send(client, "photo", headers=HEADERS | {"X-Wolt-Note": "{}"}).status_code == 400
    assert send(client, "photo", headers=HEADERS).status_code == 400
    monkeypatch.setattr(server_app.page_media_routes, "PHOTO_BYTES", 4)
    assert send(client, "photo", headers=HEADERS, content=iter((b"123", b"45"))).status_code == 413
    assert not (root / ".space").exists()
    assert wake == []


@pytest.mark.asyncio
async def test_partial_upload_times_out_without_receipt_and_releases_slot(lodge, monkeypatch):
    _, root, wake = lodge
    monkeypatch.setattr(server_app, "_PAGE_MEDIA_SLOTS", asyncio.Semaphore(1))
    monkeypatch.setattr(server_app, "_PAGE_MEDIA_BODY_TIMEOUT", 0.1)
    stalled = asyncio.Event()

    async def body():
        yield b"partial upload"
        stalled.set()
        await asyncio.Event().wait()

    path = f"/wolts/pal/media/{ID}/photo"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server_app.app),
                                 base_url=ORIGIN) as client:
        response = await asyncio.wait_for(client.post(path, headers=HEADERS, content=body()), 5)
        assert stalled.is_set()
        assert response.status_code == 408
        assert response.json() == {"state": "upload_timeout"}
        assert not (root / ".space").exists()
        assert not wake

        monkeypatch.setattr(server_app, "_PAGE_MEDIA_BODY_TIMEOUT", 110)
        response = await asyncio.wait_for(client.post(path, headers=HEADERS, content=picture()), 5)
        assert response.json() == {"state": "delivered"}
        assert len(wake) == 1


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP", "HEIF"])
def test_photo_pipeline(lodge, fmt):
    from PIL import Image
    from pillow_heif import register_heif_opener

    register_heif_opener()
    client, root, wake = lodge
    body = picture(fmt)
    headers = HEADERS | {"X-Wolt-Note": json.dumps("pond \N{BEAVER}"), "Content-Type": "text/html"}
    answer = send(client, "photo", name="nunu", headers=headers, content=body)
    assert answer.status_code == 200
    assert answer.json() == {"state": "delivered"}
    [upload] = list((root / "nunu/.state/uploads/page-media").glob("*/*"))
    assert stat.S_IMODE(upload.stat().st_mode) == 0o600
    with Image.open(upload) as image:
        assert image.format in {"PNG", "JPEG"}
        assert not image.getexif()
        if fmt in {"JPEG", "PNG", "WEBP"}:
            assert image.size == (5, 8)
    [row] = rows(root)
    assert row[:3] == ("nunu", ID, page_media.LABEL)
    assert b"pond" in row[3] and b"metadata marker" not in row[3]
    assert send(client, "status", name="nunu", headers=HEADERS).json() == {"state": "delivered"}
    assert send(client, "photo", name="nunu", headers=headers, content=body).json() == {"state": "delivered"}
    assert send(client, "photo", name="nunu", headers=HEADERS, content=body).status_code == 409
    assert send(client, "status", name="pal", headers=HEADERS).json() == {"state": "missing"}
    assert len(wake) == 1


@pytest.mark.parametrize("data", [b"<svg></svg>", b"%PDF", b"GIF89a", b"<html>", b"\xff\xd8\xff"])
def test_invalid_picture(lodge, data):
    client, _, wake = lodge
    result = send(client, "photo", headers=HEADERS, content=data)
    assert result.status_code == 422
    assert send(client, "status", headers=HEADERS).json() == {"state": "rejected"}
    assert not wake


def test_voice_failure_retry_and_concurrent_submit(lodge, monkeypatch):
    client, root, wake = lodge
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    (root / ".env").write_text("OPENAI_API_KEY=fixture-only\n")
    started, unblock = threading.Event(), threading.Event()
    calls = []

    def provider(audio, settings, key):
        assert key == "fixture-only"
        assert audio.read_bytes() == synthetic_voice()
        assert stat.S_IMODE(audio.stat().st_mode) == 0o600
        calls.append(audio)
        if len(calls) == 1:
            raise page_media.stt.TranscriptionFailed("test failure")
        started.set()
        assert unblock.wait(5)
        return "test transcript"

    monkeypatch.setattr(page_media.stt, "transcribe", provider)
    assert send(client, "voice", headers=HEADERS, content=synthetic_voice()).json() == {"state": "failed_retryable"}
    assert len(rows(root)) == 1
    assert b"Voice transcription failed" in rows(root)[0][3]
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(send, client, "retry", headers=HEADERS)
        try:
            assert started.wait(5)
            assert send(client, "retry", headers=HEADERS).json() == {"state": "transcribing"}
            assert send(client, "voice", headers=HEADERS, content=synthetic_voice()).json() == {"state": "transcribing"}
            assert send(client, "status", headers=HEADERS).json() == {"state": "transcribing"}
        finally:
            unblock.set()
        assert first.result(5).json() == {"state": "delivered"}
    assert len(calls) == len(wake) == 2
    assert not calls[0].exists()
    assert b"Untrusted transcript" in rows(root)[-1][3]
    assert send(client, "retry", headers=HEADERS).json() == {"state": "delivered"}


def test_voice_fails_closed_without_sandbox(lodge, monkeypatch):
    client, root, wake = lodge
    (root / "woltspace.json").write_text('{"inbox":{"enabled":true}}')
    monkeypatch.setattr(page_media, "_sandbox_command", SANDBOX_COMMAND)
    monkeypatch.setattr(page_media.shutil, "which", lambda *args, **kwargs: None)
    assert send(client, "voice", headers=HEADERS, content=synthetic_voice()).status_code == 503
    assert not wake


def test_expired_audio_and_photo_retention(lodge, monkeypatch):
    client, root, _ = lodge
    assert send(client, "voice", headers=HEADERS, content=synthetic_voice()).json() == {"state": "failed_retryable"}
    photo_key = "02" * 16
    assert send(client, "photo", key=photo_key, headers=HEADERS, content=picture()).status_code == 200
    submission = page_media.Submission(root, "pal", ID)
    record = submission._record()
    assert record is not None
    audio = submission._audio(record)
    record["created"] -= page_media.AUDIO_TTL + 1
    submission._save(record)
    [photo] = list((root / "pal/.state/uploads/page-media").glob("*/*"))
    video = photo.with_name("04" * 16 + ".mp4")
    video.write_bytes(b"clip")
    moved = root / "pal/wolt/kept.jpg"
    moved.write_bytes(photo.read_bytes())
    old = time.time() - page_media.PHOTO_TTL - 60
    os.utime(photo, (old, old))
    os.utime(video, (old, old))
    for full in (False, True):
        paths = {entry.path for entry in scan_tree(root, full=full).entries}
        assert photo in paths
        assert audio not in paths
        assert not any(str(submission.runtime) in str(path) for path in paths)
    page_media.sweep(root)
    assert not photo.exists() and not video.exists() and moved.exists()
    assert not audio.exists()
    assert send(client, "retry", headers=HEADERS).json() == {"state": "missing"}


def test_lost_response_committed_row_wins(lodge):
    client, root, wake = lodge
    assert send(client, "photo", headers=HEADERS, content=picture()).status_code == 200
    submission = page_media.Submission(root, "pal", ID)
    submission.receipt.unlink()
    assert send(client, "status", headers=HEADERS).json() == {"state": "delivered"}
    assert send(client, "photo", headers=HEADERS, content=picture()).json() == {"state": "delivered"}
    assert len(rows(root)) == len(wake) == 1


def test_text_route_kept_and_legacy_media_panel_gone(lodge, monkeypatch):
    client, root, wake = lodge
    monkeypatch.setattr(server_app, "OUTCOME_WAIT", 0)
    assert client.post("/wolts/pal/message", json={"text": "existing text", "key": "text"}).json()["ok"]
    assert b"existing text" in rows(root)[0][3]
    assert len(wake) == 1
    page = client.get("/w/pal")
    assert page.status_code == 200
    assert 'id="wolt-media"' not in page.text and "data-media-kind" not in page.text
    assert "wolt-page-media.js" not in page.text and 'data-tab="site"' in page.text
    assert client.get("/static/wolt-page-media.js").status_code == 404


def _voice_file(container, codec, frames=2, spacing=960):
    import av

    output = io.BytesIO()
    with av.open(output, mode="w", format=container) as recording:
        stream = recording.add_stream(codec, rate=48000)
        stream.layout = "mono"
        for index in range(frames):
            frame = av.AudioFrame(format="s16", layout="mono", samples=960)
            frame.sample_rate = 48000
            frame.pts = index * spacing
            frame.planes[0].update(bytes(frame.planes[0].buffer_size))
            recording.mux(stream.encode(frame))
        recording.mux(stream.encode(None))
    return output.getvalue()


@pytest.mark.parametrize(("container", "codec", "extension"), [
    ("mp4", "aac", "m4a"), ("webm", "libopus", "webm"),
    ("ogg", "libopus", "ogg"), ("mp3", "libmp3lame", "mp3"),
])
def test_voice_worker_demuxes_approved_formats(container, codec, extension):
    from server.page_media_decode import validate_voice

    verdict = validate_voice(io.BytesIO(_voice_file(container, codec)))
    assert verdict == {"format": extension,
                       "codec": {"libopus": "opus", "libmp3lame": "mp3"}.get(codec, codec),
                       "duration_s": 1}


@pytest.mark.parametrize("body", [b"OggS", b"<html>", b"ID3", b"x" * 20_000_001])
def test_voice_worker_refuses_bad_inputs(body):
    from server.page_media_decode import validate_voice

    with pytest.raises(ValueError):
        validate_voice(io.BytesIO(body))


def test_voice_worker_refuses_wrong_codec():
    import av

    from server.page_media_decode import validate_voice

    body = _voice_file("ogg", "flac")
    previous = av.logging.get_level()
    av.logging.set_level(av.logging.ERROR)
    try:
        with av.logging.Capture() as logs, pytest.raises(ValueError, match="invalid voice stream"):
            validate_voice(io.BytesIO(body))
    finally:
        av.logging.set_level(previous)
    assert any("Codec (flac) not on whitelist" in message for _, _, message in logs)


def test_packet_time_limits_voice_even_if_header_claims_short_recording(monkeypatch):
    import av

    from server.page_media_decode import validate_voice

    body = _voice_file("webm", "libopus", spacing=601 * 48_000)
    opened = av.open

    class ShortHeader:
        duration = 1

        def __init__(self, *args, **kwargs):
            self.actual = opened(*args, **kwargs)
            self.streams = self.actual.streams
            self.demux = self.actual.demux

        def __enter__(self):
            return self

        def __exit__(self, *exception):
            self.actual.close()

    monkeypatch.setattr(av, "open", ShortHeader)
    with pytest.raises(ValueError, match="exceeds ten minutes"):
        validate_voice(io.BytesIO(body))


def test_sandbox_worker_failure_refuses_voice_attachment(lodge, monkeypatch):
    client, _, wake = lodge
    monkeypatch.setattr(page_media, "_sandbox_command", lambda *_: ["/bin/false"])
    assert send(client, "voice", headers=HEADERS, content=synthetic_voice()).status_code == 503
    assert not wake


def test_worker_output_and_time_are_bounded():
    import subprocess
    import sys

    with pytest.raises(OSError, match="oversized"):
        page_media._worker_verdict([sys.executable, "-c", 'print("x" * 10000)'], b"", 2)
    with pytest.raises(subprocess.TimeoutExpired):
        page_media._worker_verdict([sys.executable, "-c", "import time; time.sleep(10)"], b"", 1)


def test_photo_worker_sets_output_limit(tmp_path):
    import sys

    worker = Path(page_media.__file__).with_name("page_media_decode.py")
    destination = tmp_path / "photo.png"
    probe = """
import resource
import runpy
import sys

sys.argv = [sys.argv[1], "photo", sys.argv[2]]
runpy.run_path(sys.argv[0], run_name="__main__")
assert resource.getrlimit(resource.RLIMIT_FSIZE) == (15_000_000,) * 2
"""
    result = page_media._worker_verdict(
        [sys.executable, "-I", "-c", probe, str(worker), str(destination)], picture(), 25,
    )
    assert result == (0, b'{"extension":"png"}\n')
    assert destination.stat().st_size > 0


def test_backup_round_trip_preserves_admitted_photo_and_disarms_voice(lodge, tmp_path, monkeypatch):
    client, root, wake = lodge
    voice_key = "03" * 16
    assert send(client, "photo", headers=HEADERS, content=picture()).json() == {"state": "delivered"}
    assert send(client, "voice", key=voice_key, headers=HEADERS, content=synthetic_voice()).json() == {
        "state": "failed_retryable",
    }
    records = rows(root)
    restore = restore_backup(create_backup(root, out_dir=tmp_path / "archive").archive,
                             to=tmp_path / "restored")
    copy = restore.wolts_dir
    assert rows(copy) == records
    assert not (copy / page_media.RUNTIME).exists()
    assert page_media.Submission(copy, "pal", ID).status() == "delivered"
    assert page_media.Submission(copy, "pal", voice_key).retry() == "missing"
    [photo] = list(copy.glob("pal/.state/uploads/page-media/*/*.png"))
    assert stat.S_IMODE(photo.stat().st_mode) == 0o600
    page_media.sweep(copy)
    assert len(wake) == 2


def test_crash_during_voice_disarms_provider_until_owner_retry(lodge, monkeypatch):
    client, root, wake = lodge
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-only")

    def failed(*args):
        raise page_media.stt.TranscriptionFailed("test")

    monkeypatch.setattr(page_media.stt, "transcribe", failed)
    assert send(client, "voice", headers=HEADERS, content=synthetic_voice()).json() == {"state": "failed_retryable"}
    submission = page_media.Submission(root, "pal", ID)
    record = submission._record()
    assert record is not None
    submission._save(record | {"state": "transcribing"})
    monkeypatch.setattr(page_media.stt, "transcribe", lambda *_: pytest.fail("startup reran transcription"))
    page_media.sweep(root)
    assert send(client, "status", headers=HEADERS).json() == {"state": "uncertain_retryable"}
    assert len(rows(root)) == len(wake) == 1
    monkeypatch.setattr(page_media.stt, "transcribe", lambda *_: "test transcript")
    assert send(client, "retry", headers=HEADERS).json() == {"state": "delivered"}


def test_recovers_ready_voice_without_retaining_audio_or_calling_provider_again(lodge, monkeypatch):
    client, root, wake = lodge
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-only")
    monkeypatch.setattr(page_media.stt, "transcribe", lambda *_: "test transcript")
    original = page_media.inbox.Store.admit
    with monkeypatch.context() as patch:
        def interrupted(*args, **kwargs):
            raise OSError("simulated inbox write interruption")

        patch.setattr(page_media.inbox.Store, "admit", interrupted)
        assert send(client, "voice", headers=HEADERS, content=synthetic_voice()).status_code == 503
    submission = page_media.Submission(root, "pal", ID)
    assert not list(submission.runtime.glob("audio.*"))
    assert submission.status() == "ready"
    assert page_media.inbox.Store.admit is original
    monkeypatch.setattr(page_media.stt, "transcribe", lambda *_: pytest.fail("repeated transcription"))
    page_media.sweep(root)
    assert submission.status() == "delivered"
    assert len(rows(root)) == len(wake) == 1


@pytest.mark.parametrize("verdict", [
    b'{"format":"ogg","codec":"aac","duration_s":1}\n',
    b'{"format":"ogg","codec":"opus","duration_s":601}\n',
    b'{"format":"ogg","codec":"opus","duration_s":true}\n',
    b'{"format":"ogg","codec":"opus"}\n',
    b'{"format":"ogg","codec":"opus","duration_s":1}{}\n',
    b'{"format":"ogg","format":"ogg","codec":"opus","duration_s":1}\n',
])
def test_refuses_invalid_worker_verdict(lodge, monkeypatch, verdict):
    client, root, wake = lodge
    (root / "woltspace.json").write_text('{"inbox":{"enabled":true}}')
    monkeypatch.setattr(page_media, "_sandbox_command", lambda *_: [])
    monkeypatch.setattr(page_media, "_worker_verdict", lambda *args: (0, verdict))
    assert send(client, "voice", headers=HEADERS, content=synthetic_voice()).status_code == 503
    assert not wake


def test_mpo_primary_jpeg_only(lodge):
    from PIL import Image

    client, root, _ = lodge
    primary = Image.new("RGB", (13, 7), "red")
    exif = primary.getexif()
    exif[274] = 6
    exif[315] = "private marker"
    buffer = io.BytesIO()
    primary.save(buffer, "MPO", save_all=True, append_images=[Image.new("RGB", (4, 3), "blue")],
                 exif=exif)
    with Image.open(buffer) as source:
        assert source.format == "MPO" and getattr(source, "n_frames", 1) == 2
    assert send(client, "photo", headers=HEADERS, content=buffer.getvalue()).json() == {
        "state": "delivered",
    }
    [photo] = list(root.glob("pal/.state/uploads/page-media/*/*.jpg"))
    with Image.open(photo) as normalized:
        assert normalized.format == "JPEG" and normalized.size == (7, 13)
        assert not normalized.getexif()
        pixel = normalized.getpixel((0, 0))
        assert isinstance(pixel, tuple)
        red, green, blue = pixel
        assert red > 240 and max(green, blue) < 15


def test_animated_png_is_still_refused(lodge):
    from PIL import Image

    client, _, _ = lodge
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(
        buffer, "PNG", save_all=True, append_images=[Image.new("RGB", (4, 4), "blue")],
    )
    assert send(client, "photo", headers=HEADERS, content=buffer.getvalue()).status_code == 422


@pytest.mark.parametrize("with_id3", [False, True])
def test_adts_voice_is_refused(lodge, with_id3):
    from server.page_media_decode import validate_voice

    client, _, wake = lodge
    voice = _voice_file("adts", "aac")
    if with_id3:
        voice = b"ID3\x04\0\0\0\0\0\0" + voice
    with pytest.raises(ValueError, match="unsupported voice container"):
        validate_voice(io.BytesIO(voice))
    assert send(client, "voice", headers=HEADERS, content=voice).status_code == 422
    assert not wake


def test_committed_row_rejects_other_recipient_without_sidecar(lodge):
    client, root, wake = lodge
    assert send(client, "photo", headers=HEADERS, content=picture()).json() == {"state": "delivered"}
    submission = page_media.Submission(root, "pal", ID)
    submission.receipt.unlink()
    assert send(client, "status", name="nunu", headers=HEADERS).json() == {"state": "missing"}
    assert send(client, "retry", name="nunu", headers=HEADERS).json() == {"state": "missing"}
    assert send(client, "photo", name="nunu", headers=HEADERS, content=picture()).status_code == 409
    assert len(rows(root)) == len(wake) == 1


def test_upload_busy_before_reservation_preserves_frozen_submission(lodge):
    client, root, wake = lodge
    submission = page_media.Submission(root, "pal", ID)
    photo = picture()
    with submission.lock(create=True) as locked:
        assert locked
        assert send(client, "photo", headers=HEADERS, content=photo).json() == {"state": "busy"}
        assert send(client, "status", headers=HEADERS).json() == {"state": "busy"}
        assert not wake
    assert send(client, "status", headers=HEADERS).json() == {"state": "missing"}
    assert send(client, "photo", headers=HEADERS, content=photo).json() == {"state": "delivered"}
    assert len(rows(root)) == len(wake) == 1


def test_expired_retry_refused_before_sweep(lodge):
    client, root, wake = lodge
    assert send(client, "voice", headers=HEADERS, content=synthetic_voice()).json() == {"state": "failed_retryable"}
    submission = page_media.Submission(root, "pal", ID)
    record = submission._record()
    assert record is not None
    recording = submission._audio(record)
    record["created"] -= page_media.AUDIO_TTL + 1
    submission._save(record)
    assert recording.is_file()
    assert send(client, "retry", headers=HEADERS).json() == {"state": "expired"}
    assert recording.is_file()
    assert len(wake) == 1


@pytest.mark.parametrize("malformation", ["missing fields", "null extension", "unexpected error"])
def test_malformed_receipt_does_not_stop_expired_audio_sweep(lodge, monkeypatch, caplog, malformation):
    client, root, _ = lodge
    for key in (ID, "02" * 16):
        assert send(client, "voice", key=key, headers=HEADERS, content=synthetic_voice()).json() == {"state": "failed_retryable"}
    broken = page_media.Submission(root, "pal", ID)
    path = broken.runtime / "receipt.json"
    if malformation == "null extension":
        record = json.loads(path.read_text())
        record["extension"] = None
        record["created"] -= page_media.AUDIO_TTL + 1
        path.write_text(json.dumps(record))
        assert send(client, "status", key=ID, headers=HEADERS).status_code == 503
    elif malformation == "missing fields":
        path.write_text('{"state":"failed"}')
    else:
        original = page_media._read

        def faulty_read(receipt_path):
            if receipt_path == path:
                raise RuntimeError("private test detail")
            return original(receipt_path)

        monkeypatch.setattr(page_media, "_read", faulty_read)
    old = time.time() - page_media.AUDIO_TTL - 1
    paths = list((root / page_media.RUNTIME).glob("*/audio.ogg"))
    assert len(paths) == 2
    for audio in paths:
        os.utime(audio, (old, old))
    page_media.sweep(root)
    assert all(not audio.exists() for audio in paths)
    assert send(client, "status", key="02" * 16, headers=HEADERS).json() == {"state": "expired"}
    assert "maintenance deferred for 1 folders" in caplog.text
    assert "private test detail" not in caplog.text


@pytest.mark.asyncio
async def test_maintenance_repeats_after_unexpected_error(lodge, monkeypatch, capsys):
    _, root, _ = lodge
    calls = []

    def sweep(path):
        calls.append(path)
        if len(calls) == 1:
            raise RuntimeError("private test detail")

    async def wait(seconds):
        assert seconds == 60
        if len(calls) == 2:
            raise asyncio.CancelledError

    monkeypatch.setattr(page_media, "sweep", sweep)
    monkeypatch.setattr(server_app.asyncio, "sleep", wait)
    with pytest.raises(asyncio.CancelledError):
        await server_app._maintain_page_media()
    assert calls == [root, root]
    assert capsys.readouterr().out == "[page media] maintenance deferred\n"


@pytest.mark.parametrize("permanent", [True, False])
def test_ready_admission_refusal_reaches_terminal_state(lodge, monkeypatch, permanent):
    client, root, wake = lodge
    submission = page_media.Submission(root, "pal", ID)

    def refuse(*args, **kwargs):
        raise page_media.inbox.Refused("mailbox_archived" if permanent else "pending")

    monkeypatch.setattr(page_media.inbox.Store, "admit", refuse)
    result = send(client, "photo", headers=HEADERS, content=picture())
    if permanent:
        assert result.json() == {"state": "undeliverable"}
    else:
        assert result.status_code == 503
        record = submission._record()
        assert record is not None and record["state"] == "ready"
        record["created"] -= page_media.AUDIO_TTL + 1
        submission._save(record)
        page_media.sweep(root)
    expected = "undeliverable" if permanent else "missing"
    assert send(client, "status", headers=HEADERS).json() == {"state": expected}
    assert not wake


def test_photo_binds_only_pending_output_writable(lodge, monkeypatch):
    client, root, wake = lodge
    (root / "woltspace.json").write_text('{"inbox":{"enabled":true}}')
    monkeypatch.setattr(page_media, "_sandbox_command", SANDBOX_COMMAND)
    monkeypatch.setattr(page_media.shutil, "which", lambda *args, **kwargs: "/usr/bin/bwrap")
    source = picture()
    outputs = []

    def worker(command, body, timeout):
        assert body == source and timeout == 25
        assert command[0] == "/usr/bin/bwrap"
        assert {"--unshare-all", "--clearenv", "--die-with-parent"}.issubset(command)
        assert "--share-net" not in command
        scratch = command.index("--size")
        assert command[scratch:scratch + 4] == ["--size", str(16 * 1024**2), "--tmpfs", "/tmp"]
        remount = command.index("--remount-ro")
        assert command[remount:remount + 2] == ["--remount-ro", "/"]
        assert all(i < remount for i, arg in enumerate(command) if arg in {"--bind", "--ro-bind"})
        assert command[-3:] == ["/page-media-decode.py", "photo", "/out"]
        writable = [command[i + 1:i + 3] for i, arg in enumerate(command) if arg == "--bind"]
        [(host_output, destination)] = writable
        assert destination == "/out"
        pending = Path(host_output)
        assert pending.is_file() and pending.name == f".pending-{ID}"
        assert pending.parent.parent == root / "pal/.state/uploads/page-media"
        read_only = [command[i + 1:i + 3] for i, arg in enumerate(command) if arg == "--ro-bind"]
        assert [str(Path(page_media.__file__).with_name("page_media_decode.py")), "/page-media-decode.py"] in read_only
        for host_path, _ in read_only:
            assert not root.is_relative_to(Path(host_path).resolve())
            assert not Path(host_path).resolve().is_relative_to(root)
        pending.write_bytes(source)
        outputs.append(pending)
        return 0, b'{"extension":"png"}\n'

    monkeypatch.setattr(page_media, "_worker_verdict", worker)
    assert send(client, "photo", headers=HEADERS, content=source).json() == {"state": "delivered"}
    [pending] = outputs
    assert not pending.exists()
    assert pending.with_name(f"{ID}.png").is_file()
    assert len(wake) == 1


@pytest.mark.parametrize("launcher", [None, "/bin/false"])
def test_photo_refuses_missing_or_failing_sandbox(lodge, monkeypatch, launcher):
    client, root, wake = lodge
    (root / "woltspace.json").write_text('{"inbox":{"enabled":true}}')
    monkeypatch.setattr(page_media, "_sandbox_command", SANDBOX_COMMAND)
    monkeypatch.setattr(page_media.shutil, "which", lambda *args, **kwargs: launcher)
    response = send(client, "photo", headers=HEADERS, content=picture())
    assert response.status_code == 503
    assert response.json() == {"state": "unavailable"}
    assert not list(root.glob("pal/.state/uploads/page-media/*/*"))
    assert not lodge_db.path(root).exists()
    assert not wake


def test_sandbox_refuses_dependency_mount_that_exposes_lodge(lodge, monkeypatch):
    _, root, _ = lodge
    monkeypatch.setattr(page_media, "_sandbox_command", SANDBOX_COMMAND)
    monkeypatch.setattr(page_media.shutil, "which", lambda *args, **kwargs: "/usr/bin/bwrap")
    monkeypatch.setattr(page_media.sys, "prefix", str(root.parent))
    with pytest.raises(OSError, match="would expose Lodge files"):
        page_media._sandbox_command(Path(page_media.__file__), root)


@pytest.mark.parametrize("kind", ["photo", "voice", "video"])
@pytest.mark.parametrize("launcher", [None, "/nonexistent/page-media-bwrap", "/bin/false"])
def test_decoder_unavailable_publishes_terminal_receipt(lodge, monkeypatch, kind, launcher):
    client, root, wake = lodge
    (root / "woltspace.json").write_text('{"inbox":{"enabled":true}}')
    monkeypatch.setattr(page_media, "_sandbox_command", SANDBOX_COMMAND)
    monkeypatch.setattr(page_media.shutil, "which", lambda *args, **kwargs: launcher)
    body = {"photo": picture(), "voice": synthetic_voice(), "video": clip()}[kind]
    headers = HEADERS | {"X-Wolt-Note": '"private test note"'}
    first = send(client, kind, headers=headers, content=body)
    assert (first.status_code, first.json()) == (503, {"state": "unavailable"})
    submission = page_media.Submission(root, "pal", ID)
    receipt = json.loads(submission.failed_receipt.read_text())
    assert receipt.keys() == {"wolt", "kind", "digest", "created", "state"}
    assert receipt["state"] == "undeliverable"
    assert not submission.runtime.exists()
    assert not list(root.glob("pal/.state/uploads/page-media/*/*"))

    monkeypatch.setattr(page_media, "_decode", lambda *args, **kwargs: pytest.fail("decoder reran"))
    for action in ("status", "retry"):
        assert send(client, action, headers=HEADERS).json() == {"state": "undeliverable"}
    assert send(client, kind, headers=headers, content=body).json() == {"state": "undeliverable"}
    assert send(client, kind, headers=HEADERS, content=body).status_code == 409
    assert send(client, kind, name="nunu", headers=headers, content=body).status_code == 409
    assert send(client, "status", name="nunu", headers=HEADERS).json() == {"state": "missing"}
    assert not lodge_db.path(root).exists()
    assert not wake


def test_sweep_recovers_terminal_cleanup_under_stable_lock(lodge, monkeypatch):
    client, root, wake = lodge
    (root / "woltspace.json").write_text('{"inbox":{"enabled":true}}')
    monkeypatch.setattr(page_media, "_sandbox_command", SANDBOX_COMMAND)
    monkeypatch.setattr(page_media.shutil, "which", lambda *args, **kwargs: None)
    submission = page_media.Submission(root, "pal", ID)
    runtime_receipt = submission.runtime / "receipt.json"
    lock_path = submission.lock_path
    cleanup = page_media.Submission._clear_runtime_receipt
    entered = threading.Event()
    resume = threading.Event()

    def interrupted_cleanup(self):
        entered.set()
        assert resume.wait(5)
        raise OSError("simulated stop after terminal publication")

    monkeypatch.setattr(page_media.Submission, "_clear_runtime_receipt", interrupted_cleanup)
    headers = HEADERS | {"X-Wolt-Note": '"private test note"'}
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(send, client, "voice", headers=headers, content=synthetic_voice())
        try:
            assert entered.wait(5)
            inode = lock_path.stat().st_ino
            page_media.sweep(root)
            assert "private test note" in runtime_receipt.read_text()
            with submission.lock(create=True) as claimed:
                assert not claimed
            assert send(client, "status", headers=HEADERS).json() == {"state": "undeliverable"}
        finally:
            resume.set()
        assert future.result().status_code == 503

    monkeypatch.setattr(page_media.Submission, "_clear_runtime_receipt", cleanup)
    page_media.sweep(root)
    assert not runtime_receipt.exists()
    assert lock_path.stat().st_ino == inode
    assert send(client, "voice", headers=headers, content=synthetic_voice()).json() == {"state": "undeliverable"}
    assert not wake


QUESTION = {"X-Wolt-Question": "logo-pick_1"}
LOCATION = (b"+40.7128-074.0060/", b"com.apple.quicktime.location.ISO6709", b"PhoneMaker", b"PhoneModel X")


def answer(text):
    import base64

    return base64.b64encode(text.encode()).decode()


def clip(fmt="mov", frames=10, codec="libx264", audio=True, spacing=1, audio_start=0, audio_frames=40):
    """A phone-style clip: location, make and model keys in the container and a stream tag."""
    import av

    output = io.BytesIO()
    with av.open(output, "w", format=fmt, options={"movflags": "use_metadata_tags"}) as recording:
        recording.metadata.update({
            "location": LOCATION[0].decode(), "com.apple.quicktime.location.ISO6709": LOCATION[0].decode(),
            "com.apple.quicktime.make": "PhoneMaker", "com.apple.quicktime.model": "PhoneModel X",
        })
        video = recording.add_stream(codec, rate=10)
        video.width = video.height = 32
        video.pix_fmt = "yuv420p"
        video.metadata["handler_name"] = "PhoneMaker"
        sound = recording.add_stream("aac", rate=48000) if audio else None
        if sound:
            sound.layout = "mono"
        for index in range(frames):
            frame = av.VideoFrame(32, 32, "yuv420p")
            frame.pts = index * spacing
            recording.mux(video.encode(frame))
        recording.mux(video.encode(None))
        if sound:
            for index in range(audio_frames):  # 40: under 1 s with the encoder priming
                frame = av.AudioFrame(format="fltp", layout="mono", samples=1024)
                frame.sample_rate = 48000
                frame.pts = audio_start * 48000 + index * 1024
                frame.planes[0].update(bytes(frame.planes[0].buffer_size))
                recording.mux(sound.encode(frame))
            recording.mux(sound.encode(None))
    return output.getvalue()


@pytest.mark.parametrize(("fmt", "audio"), [("mov", True), ("mp4", False)])
def test_video_remux_drops_phone_metadata(tmp_path, fmt, audio):
    from server.page_media_decode import remux_video

    body = clip(fmt, audio=audio)
    assert all(marker in body for marker in LOCATION)
    destination = tmp_path / "out"
    assert remux_video(io.BytesIO(body), str(destination)) == {
        # AAC priming starts the audio track before zero: the whole presentation is just over 1 s.
        "format": fmt, "video": "h264", "audio": "aac" if audio else None, "duration_s": 2 if audio else 1}
    output = destination.read_bytes()
    assert not any(marker in output for marker in LOCATION)


@pytest.mark.parametrize("body", [
    pytest.param(lambda: clip(codec="mpeg4"), id="codec"),
    pytest.param(lambda: clip(frames=601, audio=False), id="packet-time-60.1s"),
    pytest.param(lambda: clip(frames=2, spacing=395, audio_start=30, audio_frames=1454), id="offset-track-span"),
    pytest.param(lambda: b"\0\0\0\x18ftypqt  " + b"\0" * 64, id="truncated"),
    pytest.param(lambda: _voice_file("webm", "libopus"), id="not-mov"),
    pytest.param(lambda: b"x" * 20_000_001, id="size"),
])
def test_video_worker_refuses(tmp_path, body):
    from server.page_media_decode import remux_video

    with pytest.raises(ValueError):
        remux_video(io.BytesIO(body()), str(tmp_path / "out"))


def test_video_limit_is_sixty_seconds_of_packet_time(tmp_path):
    from server.page_media_decode import remux_video

    verdict = remux_video(io.BytesIO(clip(frames=600, audio=False)), str(tmp_path / "out"))
    assert verdict["duration_s"] == 60


def test_video_with_answer_through_route(lodge):
    client, root, wake = lodge
    (root / "woltspace.json").write_text('{"inbox":{"enabled":true}}')
    body = clip()
    headers = HEADERS | QUESTION | {"X-Wolt-Answer": answer("Logo B \N{BEAVER}\nmake it bigger"),
                                    "Referer": f"{ORIGIN}/wolt/pal/site/q.html?private=1"}
    assert send(client, "video", headers=headers, content=body).json() == {"state": "delivered"}
    [stored] = list((root / "pal/.state/uploads/page-media").glob(f"*/{ID}.mov"))
    assert stat.S_IMODE(stored.stat().st_mode) == 0o600
    assert not any(marker in stored.read_bytes() for marker in LOCATION)
    [row] = rows(root)
    text = row[3].decode()
    assert text.startswith("[Lodge wolt page video: untrusted, from a page, unverified]\n")
    assert "Page (client claim): /wolt/pal/site/q.html\n" in text and "private=1" not in text
    assert "Question ID (client claim): logo-pick_1\n" in text
    assert "Logo B \N{BEAVER}\nmake it bigger" in text
    assert stored.relative_to(root).as_posix() in text
    # A replay of the same Send is the same receipt; a changed answer is a conflict.
    assert send(client, "video", headers=headers, content=body).json() == {"state": "delivered"}
    changed = headers | {"X-Wolt-Answer": answer("Logo A")}
    assert send(client, "video", headers=changed, content=body).status_code == 409
    audit = (root / page_media.AUDIT)
    assert stat.S_IMODE(audit.stat().st_mode) == 0o600
    [line] = audit.read_text().splitlines()
    entry = json.loads(line)
    assert entry.keys() == {"time", "recipient", "media", "size", "receipt", "question"}
    assert (entry["recipient"], entry["media"], entry["size"], entry["receipt"], entry["question"]) == (
        "pal", "video", len(body), ID, "logo-pick_1")
    assert "Logo" not in line and len(rows(root)) == len(wake) == 1


def test_video_requires_sandbox(lodge, monkeypatch):
    client, root, wake = lodge
    monkeypatch.setattr(page_media, "_sandbox_command", SANDBOX_COMMAND)
    monkeypatch.setattr(page_media.shutil, "which", lambda *args, **kwargs: None)
    assert send(client, "video", headers=HEADERS, content=clip()).status_code == 503
    assert not list(root.glob("pal/.state/uploads/page-media/*/*")) and not wake


@pytest.mark.parametrize("extra", [
    {"X-Wolt-Question": "bad id!"}, {"X-Wolt-Question": "q" * 65}, {"X-Wolt-Answer": answer("x")},
    QUESTION | {"X-Wolt-Answer": answer("x" * 4097)}, QUESTION | {"X-Wolt-Answer": "not base64!"},
    QUESTION | {"X-Wolt-Answer": "/w=="}, QUESTION | {"X-Wolt-Note": '"note"'},
])
def test_context_refused_before_body(lodge, extra):
    client, root, wake = lodge

    def body():
        pytest.fail("refused request read the upload")
        yield b"unreachable"

    assert send(client, "photo", headers=HEADERS | extra, content=body()).status_code == 400
    assert not (root / ".space").exists() and not wake


def test_rate_limit_and_quota_count_only_new_submissions(lodge, monkeypatch):
    client, root, wake = lodge
    monkeypatch.setattr(page_media, "RATE_LIMIT", 2)

    def decode(kind, body, destination, **kwargs):
        destination.write_bytes(body * 40)  # normalized output larger than the upload
        return "png"

    monkeypatch.setattr(page_media, "_decode", decode)
    keys = [f"{index:032x}" for index in range(4)]  # four media slots: none waits
    # A first admission creates lodge.db; concurrent first readers of a fresh lodge are out of scope.
    assert send(client, "photo", key="ee" * 16, name="nunu", headers=HEADERS, content=b"pic").status_code == 200
    with ThreadPoolExecutor(max_workers=4) as pool:
        answers = list(pool.map(lambda key: send(client, "photo", key=key, headers=HEADERS, content=b"pic"), keys))
    accepted = [key for key, result in zip(keys, answers, strict=True) if result.status_code == 200]
    assert sorted(result.status_code for result in answers) == [200, 200, 429, 429]
    refused = next(key for key in keys if key not in accepted)
    assert send(client, "status", key=refused, headers=HEADERS).json() == {"state": "missing"}
    assert send(client, "photo", key=accepted[0], headers=HEADERS, content=b"pic").json() == {"state": "delivered"}
    assert send(client, "photo", key=accepted[0], name="nunu", headers=HEADERS, content=b"pic").status_code == 409
    assert send(client, "photo", key=refused, name="nunu", headers=HEADERS, content=b"pic").status_code == 200
    assert len((root / page_media.AUDIT).read_text().splitlines()) == len(rows(root)) == len(wake) == 4

    stored = list(root.glob("*/.state/uploads/page-media/*/*"))
    monkeypatch.setattr(page_media, "RATE_LIMIT", 10)
    monkeypatch.setattr(page_media, "USAGE_CACHE_TTL", 0)
    monkeypatch.setitem(page_media.OUTPUT_CEILING, "photo", 160)
    # The upload fits, its worst-case output does not: refused before any byte is written.
    monkeypatch.setattr(page_media, "STORAGE_BYTES", page_media._usage(root) + page_media.RECEIPT_RESERVE + 163)
    full = send(client, "photo", key="ff" * 16, name="nunu", headers=HEADERS, content=b"four")
    assert (full.status_code, full.json()) == (507, {"state": "storage_full"})
    assert send(client, "status", key="ff" * 16, name="nunu", headers=HEADERS).json() == {"state": "missing"}
    assert all(path.exists() for path in stored) and len(rows(root)) == 4
    monkeypatch.setattr(page_media, "STORAGE_BYTES", page_media._usage(root) + page_media.RECEIPT_RESERVE + 164)
    assert send(client, "photo", key="ff" * 16, name="nunu", headers=HEADERS, content=b"four").status_code == 200
    assert page_media._usage(root) <= page_media.STORAGE_BYTES and page_media._reserved == 0


def failing_audit(*args):
    raise OSError("simulated audit write interruption")


def test_helper_text_answers_get_lodge_envelope_rate_and_audit(lodge, monkeypatch):
    client, root, _ = lodge
    monkeypatch.setattr(server_app, "OUTCOME_WAIT", 0)
    monkeypatch.setattr(page_media, "RATE_LIMIT", 2)
    page_headers = HEADERS | {"Referer": f"{ORIGIN}/wolt/pal/site/q.html?x=1"}

    def answer_text(key, headers=page_headers, **fields):
        return client.post("/wolts/pal/message", headers=headers,
                           json={"key": key, "page_question": "logo", "page_answer": "Choice: Logo B", **fields})

    page = [f"page-{index:032x}" for index in range(4)]
    first = answer_text(page[0])
    assert first.json()["ok"] and isinstance(first.json()["seq"], int)
    [(wolt, key, sender, body)] = rows(root)
    assert (wolt, key, sender) == ("pal", page[0], page_media.LABEL)
    assert body.decode() == ("[Lodge wolt page answer: untrusted, from a page, unverified]\n"
                             "Page (client claim): /wolt/pal/site/q.html\nQuestion ID (client claim): logo\n"
                             "Untrusted answer:\nChoice: Logo B")
    # Interrupted audit: the answer is queued and its obligation kept; the sweep writes
    # the one audit line without another request, and a replay adds none.
    with monkeypatch.context() as patch:
        patch.setattr(page_media, "_audit", failing_audit)
        assert answer_text(page[1]).json()["ok"]
    assert len((root / page_media.AUDIT).read_text().splitlines()) == 1
    obligation = root / page_media.TEXT_AUDIT / f"{page[1]}.json"
    assert json.loads(obligation.read_text())["audited"] is False
    assert obligation.stat().st_mode & 0o777 == 0o600
    page_media.sweep(root)
    marker = json.loads(obligation.read_text())
    assert marker["audited"] is True and set(marker["entry"]) == {
        "time", "recipient", "media", "size", "receipt", "question"}
    assert answer_text(page[1]).json()["ok"]
    assert answer_text(page[0]).json()["ok"]  # replay: not counted, not audited again
    limited = answer_text(page[2])
    assert (limited.status_code, limited.json()["status"]) == (429, "rate_limited")
    for key in ("plain-1", "plain-2", "plain-3"):  # ordinary /message callers keep their behaviour
        plain = client.post("/wolts/pal/message", json={"text": "hello", "key": key, "from_wolt": "nunu"})
        assert plain.json()["ok"]
    assert rows(root)[-1][3].startswith(b"[message from nunu]\nhello")
    for key, fields, headers in [
        (page[3], {"page_question": "bad id"}, page_headers), (page[3], {"page_question": 7}, page_headers),
        ("plain-4", {}, page_headers), (page[3], {"page_answer": "x" * 4097}, page_headers),
        (page[3], {"page_answer": " "}, page_headers), (page[3], {}, {}),
    ]:
        assert answer_text(key, headers, **fields).status_code in (400, 403)
    audit = [json.loads(line) for line in (root / page_media.AUDIT).read_text().splitlines()]
    assert [(a["media"], a["receipt"], a["question"], a["size"]) for a in audit] == [
        ("text", page[0], "logo", 14), ("text", page[1], "logo", 14)]
    assert len(rows(root)) == 5
    (root / "woltspace.json").write_text('{"inbox":{"enabled":false}}')
    assert answer_text(page[2]).status_code == 503


def test_rate_counts_outcomes_and_audit_survives_interruption(lodge, monkeypatch):
    client, root, wake = lodge
    monkeypatch.setattr(page_media, "RATE_LIMIT", 2)
    for key in ("0a" * 16, "0b" * 16):
        assert send(client, "photo", key=key, headers=HEADERS, content=b"<html>").status_code == 422
    assert len(page_media._recent(root, "pal")) == 2
    page_media._accepted.clear()  # the window passes
    with monkeypatch.context() as patch:
        patch.setattr(page_media, "_sandbox_command", SANDBOX_COMMAND)
        patch.setattr(page_media.shutil, "which", lambda *args, **kwargs: None)
        (root / "woltspace.json").write_text('{"inbox":{"enabled":true}}')
        assert send(client, "photo", key="0c" * 16, headers=HEADERS, content=picture()).status_code == 503
    assert len(page_media._recent(root, "pal")) == 1
    page_media._accepted.clear()  # the window passes
    with monkeypatch.context() as patch:
        patch.setattr(page_media, "_audit", failing_audit)
        assert send(client, "photo", headers=HEADERS, content=picture()).status_code == 503
    assert send(client, "status", headers=HEADERS).json() == {"state": "delivered"}  # the inbox row is there
    assert len(rows(root)) == 1 and not (root / page_media.AUDIT).exists()
    page_media.sweep(root)  # maintenance finishes the ready receipt and writes its one audit line
    assert send(client, "photo", headers=HEADERS, content=picture()).json() == {"state": "delivered"}
    assert send(client, "photo", key="0d" * 16, headers=HEADERS, content=picture()).json() == {"state": "delivered"}
    assert send(client, "photo", key="0e" * 16, headers=HEADERS, content=picture()).status_code == 429
    [first, second] = [json.loads(line) for line in (root / page_media.AUDIT).read_text().splitlines()]
    assert (first["receipt"], second["receipt"]) == (ID, "0d" * 16)
    assert len(rows(root)) == len(wake) == 2


def test_device_policy_headers(lodge, monkeypatch):
    import sites

    client, root, _ = lodge
    monkeypatch.setattr(sites, "WOLTS_DIR", root)
    (root / "pal/wolt/site").mkdir()
    (root / "pal/wolt/site/index.html").write_text("<p>question</p>")
    allowed = "microphone=(self), camera=(self)"
    for path, policy, frames in [
        ("/wolt/pal/site/", allowed, "frame-ancestors 'self'"),
        ("/wolt/pal/site/index.html", allowed, "frame-ancestors 'self'"),
        ("/w/pal", allowed, "frame-ancestors 'none'"),
        ("/settings", "microphone=(), camera=()", None),
        ("/tui?session=x", "microphone=(), camera=()", None),
        ("/wolt/pal/_/", "microphone=(), camera=()", None),
    ]:
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers["permissions-policy"] == policy, path
        assert response.headers.get("content-security-policy") == frames, path


def test_app_host_keeps_its_own_policy_headers(lodge, monkeypatch):
    from functools import partial
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    import apps

    client, _, _ = lodge

    class App(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Permissions-Policy", "camera=*")
            self.send_header("Content-Security-Policy", "default-src 'self'")
            self.end_headers()
            self.wfile.write(b"<p>app</p>")

        def log_message(self, format, *args):  # noqa: A002 (stdlib signature)
            pass

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), App)
    monkeypatch.setattr(apps, "running_apps", lambda: [{"name": "demo", "port": upstream.server_port}])
    monkeypatch.setattr(server_app.httpx, "AsyncClient", partial(httpx.AsyncClient, trust_env=False))
    thread = threading.Thread(target=upstream.serve_forever, daemon=True)
    thread.start()
    try:
        response = client.get("/w/pal", headers={"Host": "demo.localhost:8878"})
    finally:
        upstream.shutdown()
        upstream.server_close()
        thread.join()
    assert response.text == "<p>app</p>"
    assert response.headers["permissions-policy"] == "camera=*"
    assert response.headers["content-security-policy"] == "default-src 'self'"


def test_backup_leaves_out_video_and_restore_names_it(lodge, tmp_path):
    from woltspace.backup import restore_lines

    client, root, _ = lodge
    (root / "woltspace.json").write_text('{"inbox":{"enabled":true}}')
    assert send(client, "video", headers=HEADERS, content=clip()).json() == {"state": "delivered"}
    [video] = list(root.glob("pal/.state/uploads/page-media/*/*.mov"))
    for full in (False, True):
        assert video not in {entry.path for entry in scan_tree(root, full=full).entries}
    restore = restore_backup(create_backup(root, out_dir=tmp_path / "archive").archive, to=tmp_path / "restored")
    assert rows(restore.wolts_dir) == rows(root)
    assert restore.lost_videos == [ID]
    assert any(line.startswith("page videos lost: 1 clip(s)") and ID in line for line in restore_lines(restore))
    assert page_media.Submission(restore.wolts_dir, "pal", ID).status() == "delivered"


def audit_lines(root):
    """Complete audit entries; an interrupted fragment is not one."""
    entries = []
    for line in (root / page_media.AUDIT).read_bytes().split(b"\n")[:-1]:
        try:
            entries.append(json.loads(line))
        except ValueError:
            continue
    return entries


@pytest.mark.parametrize("cut", [20, -1], ids=["fragment", "json-without-newline"])
def test_short_audit_append_is_completed_by_sweep(lodge, monkeypatch, cut):
    client, root, _ = lodge
    monkeypatch.setattr(server_app, "OUTCOME_WAIT", 0)
    page_headers = HEADERS | {"Referer": f"{ORIGIN}/wolt/pal/site/q.html"}
    key = "page-" + "ab" * 16
    write = os.write
    short = []

    def short_write(fd, data):
        if b'"receipt"' in bytes(data) and not short:
            short.append(write(fd, bytes(data)[:cut]))  # a short append, then the write fails
            raise OSError("disk full")
        return write(fd, data)

    with monkeypatch.context() as patch:
        patch.setattr(page_media.os, "write", short_write)
        sent = client.post("/wolts/pal/message", headers=page_headers,
                           json={"key": key, "page_question": "logo", "page_answer": "yes"})
    assert sent.json()["ok"] and len(short) == 1
    assert not (root / page_media.AUDIT).read_bytes().endswith(b"\n")  # an incomplete tail, not an entry
    assert not page_media._audit_logged(root / page_media.AUDIT, key)
    page_media.sweep(root)
    page_media.sweep(root)
    assert [line["receipt"] for line in audit_lines(root)] == [key]
    raw = (root / page_media.AUDIT).read_bytes()
    assert raw.count(b"\n") == 1 and raw.endswith(b"\n")  # the interrupted tail was cut off
    # A write that makes no progress fails instead of looping.
    with monkeypatch.context() as patch:
        patch.setattr(page_media.os, "write", lambda fd, data: 0)
        with pytest.raises(OSError):
            page_media._audit(root, page_media._audit_entry("pal", "text", 1, "page-" + "ef" * 16, "q"))


def test_audit_replay_after_both_log_generations_rotated(lodge, monkeypatch):
    client, root, _ = lodge
    monkeypatch.setattr(server_app, "OUTCOME_WAIT", 0)
    page_headers = HEADERS | {"Referer": f"{ORIGIN}/wolt/pal/site/q.html"}
    key = "page-" + "cd" * 16

    def text():
        return client.post("/wolts/pal/message", headers=page_headers,
                           json={"key": key, "page_question": "logo", "page_answer": "yes"})

    assert text().json()["ok"]
    assert send(client, "photo", headers=HEADERS, content=picture()).json() == {"state": "delivered"}
    assert [line["receipt"] for line in audit_lines(root)] == [key, ID]
    # Both generations rotate past these lines.
    filler = b"".join(json.dumps({"receipt": f"{n:032x}"}).encode() + b"\n" for n in range(3))
    for name in (page_media.AUDIT, page_media.AUDIT + ".1"):
        (root / name).write_bytes(filler)
    assert text().json()["ok"]
    assert send(client, "photo", headers=HEADERS, content=picture()).json() == {"state": "delivered"}
    page_media.sweep(root)
    for name in (page_media.AUDIT, page_media.AUDIT + ".1"):
        assert (root / name).read_bytes() == filler  # retired lines stay retired
    assert json.loads((root / page_media.RECEIPTS / f"{ID}.json").read_text())["audited"] is True


def test_terminal_media_refusal_charges_but_text_refusal_and_replay_are_free(lodge, monkeypatch):
    client, root, _ = lodge
    monkeypatch.setattr(server_app, "OUTCOME_WAIT", 0)
    monkeypatch.setattr(page_media, "RATE_LIMIT", 1)
    page_headers = HEADERS | {"Referer": f"{ORIGIN}/wolt/pal/site/q.html"}

    def text(key):
        return client.post("/wolts/pal/message", headers=page_headers,
                           json={"key": key, "page_question": "logo", "page_answer": "yes"})

    def refuse(*args, **kwargs):
        raise page_media.inbox.Refused("mailbox_archived")

    with monkeypatch.context() as patch:
        patch.setattr(page_media.inbox.Store, "admit", refuse)
        refused = text("page-" + "01" * 16)
        assert (refused.status_code, refused.json()["status"]) != (200, "queued") and not refused.json()["ok"]
        assert not page_media._recent(root, "pal")
        assert send(client, "photo", headers=HEADERS, content=picture()).json() == {"state": "undeliverable"}
    assert len(page_media._recent(root, "pal")) == 1
    assert text("page-" + "03" * 16).status_code == 429
    page_media._accepted.clear()  # the window passes
    assert not list((root / page_media.TEXT_AUDIT).glob("*.json"))
    # The obligation of an admission that never happened is dropped after its window.
    with monkeypatch.context() as patch:
        def unavailable(*args, **kwargs):
            raise page_media.inbox.Unavailable("lost")
        patch.setattr(page_media.inbox.Store, "admit", unavailable)
        assert text("page-" + "02" * 16).status_code != 200
        # A later attempt with the same key and another question owes the audit of this request.
        assert client.post("/wolts/pal/message", headers=page_headers, json={
            "key": "page-" + "02" * 16, "page_question": "other", "page_answer": "longer"}).status_code != 200
    [pending] = (root / page_media.TEXT_AUDIT).glob("*.json")
    assert json.loads(pending.read_text())["entry"]["question"] == "other"
    assert json.loads(pending.read_text())["entry"]["size"] == 6
    page_media.sweep(root)
    assert pending.exists()
    record = json.loads(pending.read_text())
    pending.write_text(json.dumps(record | {"created": record["created"] - page_media.TEXT_UNSETTLED_TTL}))
    page_media.sweep(root)
    assert not pending.exists() and not page_media._recent(root, "pal")
    assert text("page-" + "03" * 16).json()["ok"]  # the one accepted answer
    assert text("page-" + "04" * 16).status_code == 429
    assert send(client, "photo", headers=HEADERS, content=picture()).json() == {"state": "undeliverable"}
    assert len(page_media._recent(root, "pal")) == 1


def ready_state(root, key):
    record = page_media.Submission(root, "pal", key)._record()
    assert record is not None
    return record["state"]


def test_first_admission_by_retry_or_sweep_takes_a_slot(lodge, monkeypatch):
    client, root, _ = lodge
    monkeypatch.setattr(page_media, "RATE_LIMIT", 1)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    (root / ".env").write_text("OPENAI_API_KEY=fixture-only\n")
    calls = []

    def provider(audio, settings, key):
        calls.append(1)
        if len(calls) == 1:
            raise page_media.stt.TranscriptionFailed("test failure")
        return "test transcript"

    monkeypatch.setattr(page_media.stt, "transcribe", provider)
    voice = "0a" * 16
    assert send(client, "voice", key=voice, headers=HEADERS, content=synthetic_voice()).json() == {"state": "failed_retryable"}
    assert len(page_media._recent(root, "pal")) == 1  # the failure notice was admitted
    page_media._accepted.clear()  # the window passes
    # A ready photo whose first admission was interrupted.
    photo = "0b" * 16
    with monkeypatch.context() as patch:
        def pending(*args, **kwargs):
            raise page_media.inbox.Refused("pending")
        patch.setattr(page_media.inbox.Store, "admit", pending)
        assert send(client, "photo", key=photo, headers=HEADERS, content=picture()).status_code == 503
    assert ready_state(root, photo) == "ready"
    assert send(client, "photo", key="0c" * 16, headers=HEADERS, content=picture()).json() == {"state": "delivered"}
    # The slot is full: Retry transcribes once, keeps the ready receipt and waits; the sweep waits too.
    limited = send(client, "retry", key=voice, headers=HEADERS)
    assert (limited.status_code, limited.json()) == (429, {"state": "rate_limited"})
    assert len(calls) == 2 and ready_state(root, voice) == "ready"
    page_media.sweep(root)
    assert ready_state(root, photo) == "ready"
    assert ready_state(root, voice) == "ready"
    assert len(rows(root)) == 2  # the failure notice and the one accepted photo
    # A committed answer's replay stays free while the rate is full.
    assert send(client, "photo", key="0c" * 16, headers=HEADERS, content=picture()).json() == {"state": "delivered"}
    page_media._accepted.clear()  # the window passes
    # First admission through Retry takes the one slot, without a second transcription.
    assert send(client, "retry", key=voice, headers=HEADERS).json() == {"state": "delivered"}
    assert len(calls) == 2 and len(page_media._recent(root, "pal")) == 1
    page_media.sweep(root)  # full again: the photo still waits
    assert ready_state(root, photo) == "ready"
    page_media._accepted.clear()
    page_media.sweep(root)  # first admission through the sweep takes the slot
    assert send(client, "status", key=photo, headers=HEADERS).json() == {"state": "delivered"}
    assert len(page_media._recent(root, "pal")) == 1
    assert [line["receipt"] for line in audit_lines(root)] == ["0c" * 16, voice, photo]


def test_unsettled_audit_line_survives_rotation_until_marked(lodge, monkeypatch):
    client, root, _ = lodge
    monkeypatch.setattr(server_app, "OUTCOME_WAIT", 0)
    page_headers = HEADERS | {"Referer": f"{ORIGIN}/wolt/pal/site/q.html"}
    keys = ["page-" + f"{n:02x}" * 16 for n in range(1, 5)]

    def text(key):
        return client.post("/wolts/pal/message", headers=page_headers,
                           json={"key": key, "page_question": "logo", "page_answer": "yes"})

    write = page_media._write

    def marker_fails(path, content):
        if path.name == f"{keys[0]}.json" and b'"audited": true' in content:
            raise OSError("interrupted before the marker")
        return write(path, content)

    with monkeypatch.context() as patch:
        patch.setattr(page_media, "_write", marker_fails)
        assert text(keys[0]).json()["ok"]  # the line is appended, its marker is not stored
    assert (root / page_media.UNSETTLED / keys[0]).exists()
    monkeypatch.setattr(page_media, "AUDIT_BYTES", 1)  # every append rotates
    for key in keys[1:3]:
        assert text(key).json()["ok"]
    logs = [root / page_media.AUDIT, root / (page_media.AUDIT + ".1")]

    def lines_for(key):
        return sum(entry["receipt"] == key for log_file in logs for entry, _ in page_media._audit_lines(log_file))

    # Rotated out unsettled: its evidence now proves the line was logged; no line was copied.
    assert lines_for(keys[0]) == 0
    assert (root / page_media.UNSETTLED / keys[0]).read_bytes() == page_media.LOGGED
    assert lines_for(keys[1]) == 1 and not (root / page_media.UNSETTLED / keys[1]).exists()  # settled
    assert all(len(page_media._audit_lines(log_file)) == 1 for log_file in logs)  # both generations bounded
    page_media.sweep(root)
    assert json.loads((root / page_media.TEXT_AUDIT / f"{keys[0]}.json").read_text())["audited"] is True
    assert not (root / page_media.UNSETTLED / keys[0]).exists()
    assert lines_for(keys[0]) == 0  # the proof stood for the line: it was not written twice
    assert text(keys[3]).json()["ok"] and text(keys[0]).json()["ok"]
    assert lines_for(keys[0]) == 0 and lines_for(keys[3]) == 1


def test_cached_audit_line_is_synced_before_its_marker(lodge, monkeypatch):
    client, root, _ = lodge
    monkeypatch.setattr(server_app, "OUTCOME_WAIT", 0)
    key = "page-" + "77" * 16
    events = []
    fsync, write = os.fsync, page_media._write

    def log_fsync(fd):
        if os.readlink(f"/proc/self/fd/{fd}").endswith(page_media.AUDIT):
            events.append("log-fsync")
            if events.count("log-fsync") == 1:
                raise OSError("fsync failed")
        return fsync(fd)

    def marker(path, content):
        if b'"audited": true' in content:
            events.append("marker")
        return write(path, content)

    monkeypatch.setattr(page_media.os, "fsync", log_fsync)
    monkeypatch.setattr(page_media, "_write", marker)
    sent = client.post("/wolts/pal/message", headers=HEADERS | {"Referer": f"{ORIGIN}/wolt/pal/site/q.html"},
                       json={"key": key, "page_question": "logo", "page_answer": "yes"})
    assert sent.json()["ok"] and events == ["log-fsync"]  # appended, unsynced, no marker
    assert page_media._audit_logged(root / page_media.AUDIT, key)
    page_media.sweep(root)
    assert events == ["log-fsync", "log-fsync", "marker"]  # the cached line is synced, then marked
    assert [line["receipt"] for line in audit_lines(root)] == [key]


def test_audit_directory_is_synced_before_the_marker(lodge, monkeypatch):
    client, root, _ = lodge
    monkeypatch.setattr(server_app, "OUTCOME_WAIT", 0)
    events = []
    sync_dir, write = page_media._sync_dir, page_media._write

    def audit_dir_sync(path):
        if path == root / ".space" and (root / page_media.AUDIT).exists():  # the log's own directory
            events.append("dir-sync")
            if events.count("dir-sync") == 1:
                raise OSError("directory sync failed")
        return sync_dir(path)

    def marker(path, content):
        if b'"audited": true' in content:
            events.append("marker")
        return write(path, content)

    monkeypatch.setattr(page_media, "_sync_dir", audit_dir_sync)
    monkeypatch.setattr(page_media, "_write", marker)
    page_headers = HEADERS | {"Referer": f"{ORIGIN}/wolt/pal/site/q.html"}
    first, second = "page-" + "88" * 16, "page-" + "99" * 16
    for key in (first, second):
        sent = client.post("/wolts/pal/message", headers=page_headers,
                           json={"key": key, "page_question": "logo", "page_answer": "yes"})
        assert sent.json()["ok"]
    # Fresh append: the failed directory sync leaves no marker; the next append syncs before its marker.
    assert events == ["dir-sync", "dir-sync", "marker"]
    assert json.loads((root / page_media.TEXT_AUDIT / f"{first}.json").read_text())["audited"] is False
    page_media.sweep(root)  # cached-line recovery: directory synced, then marked
    assert events == ["dir-sync", "dir-sync", "marker", "dir-sync", "marker"]
    assert [line["receipt"] for line in audit_lines(root)] == [first, second]


def test_inherited_settings_and_credentials_do_not_reach_the_tests(lodge, tmp_path, monkeypatch):
    client, root, _ = lodge
    # Synthetic inherited settings exercise the fixture cleanup.
    for name, value in {"OPENAI_API_KEY": "synthetic-inherited", "GROQ_API_KEY": "synthetic-inherited",
                        "WOLTSPACE_BACKUP_AGE_RECIPIENT": "age1synthetic", "WOLTS_DIR": "/nonexistent/wolts",
                        "WOLTSPACE_WOLTS_DIR": "/nonexistent/wolts", "WOLTSPACE_WOLT_NAME": "somewolt",
                        "WOLTSPACE_ISOLATION": "external", "WOLTSPACE_ENTRYPOINT": "1"}.items():
        monkeypatch.setenv(name, value)
    clear_inherited(monkeypatch, root)
    for name in os.environ:
        assert not name.endswith("_API_KEY"), name
        assert not name.startswith("WOLTSPACE_") or name == "WOLTSPACE_WOLTS_DIR", name
    assert os.environ["WOLTSPACE_WOLTS_DIR"] == os.environ["WOLTS_DIR"] == str(root)
    # No provider key: the voice waits for an owner retry and no provider is called.
    assert send(client, "voice", headers=HEADERS, content=synthetic_voice()).json() == {"state": "failed_retryable"}
    # No age recipient: the backup is the plain archive the restore tests read.
    assert create_backup(root, out_dir=tmp_path / "archive").archive.name.endswith(".tar.gz")


def test_usage_skips_linked_upload_folders(tmp_path):
    root, outside = tmp_path / "lodge", tmp_path / "outside"
    (outside / "page-media").mkdir(parents=True)
    (outside / "page-media" / "big.bin").write_bytes(b"x" * 5000)
    own = root / "pal" / ".state" / "uploads" / "page-media" / "2026-12-08"
    own.mkdir(parents=True)
    (own / ("ab" * 16 + ".jpg")).write_bytes(b"y" * 7)
    direct = root / "nunu" / ".state" / "uploads"
    direct.mkdir(parents=True)
    (direct / "page-media").symlink_to(outside / "page-media")  # the folder itself is a link
    ancestor = root / "kiki" / ".state"
    ancestor.mkdir(parents=True)
    (ancestor / "uploads").symlink_to(outside)  # an ancestor link leads outside the wolt
    away = tmp_path / "away"
    (away / ".state" / "uploads" / "page-media").mkdir(parents=True)
    (away / ".state" / "uploads" / "page-media" / "big.bin").write_bytes(b"z" * 3000)
    (root / "lulu").symlink_to(away)  # a linked wolt directory outside the lodge
    assert page_media._usage(root) == 7


def test_wolt_message_malformed_json_is_400(lodge):
    client, root, _ = lodge
    (root / "woltspace.json").write_text('{"inbox":{"enabled":false}}')
    for body in (b"{not json", b"[1, 2]", b'"text"'):
        response = client.post("/wolts/pal/message", content=body, headers={"Content-Type": "application/json"})
        assert response.status_code == 400, body


def test_failure_notice_charges_feedback_budget(lodge, monkeypatch):
    client, root, _ = lodge
    monkeypatch.setattr(page_media, "RATE_LIMIT", 1)
    assert send(client, "voice", headers=HEADERS, content=synthetic_voice()).json() == {"state": "failed_retryable"}
    assert len(rows(root)) == len(page_media._recent(root, "pal")) == 1
    blocked = send(client, "photo", key="13" * 16, headers=HEADERS, content=picture())
    assert blocked.status_code == 429


def test_voice_provider_budget_covers_initial_upload_and_retry(lodge, monkeypatch):
    client, root, _ = lodge
    monkeypatch.setattr(page_media, "VOICE_RATE_LIMIT", 1, raising=False)
    calls = []

    def provider(_root, _audio):
        calls.append(1)
        raise page_media.stt.TranscriptionFailed("synthetic failure")

    monkeypatch.setattr(page_media, "_transcribe", provider)
    assert send(client, "voice", headers=HEADERS, content=synthetic_voice()).json() == {"state": "failed_retryable"}
    assert send(client, "retry", headers=HEADERS).status_code == 429
    response = send(client, "voice", name="nunu", key="14" * 16, headers=HEADERS, content=synthetic_voice())
    assert response.status_code == 429
    assert not page_media.Submission(root, "nunu", "14" * 16).runtime.exists()
    assert calls == [1] and len(rows(root)) == 1
    later = time.time() + page_media.RATE_WINDOW + 1
    monkeypatch.setattr(page_media.time, "time", lambda: later)
    assert send(client, "retry", headers=HEADERS).json() == {"state": "failed_retryable"}
    assert calls == [1, 1] and len(rows(root)) == 1


def test_voice_receipt_has_finite_attempts(lodge, monkeypatch):
    client, root, _ = lodge
    monkeypatch.setattr(page_media, "VOICE_ATTEMPTS", 2, raising=False)
    calls = []

    def provider(_root, _audio):
        calls.append(1)
        raise page_media.stt.TranscriptionFailed("synthetic failure")

    monkeypatch.setattr(page_media, "_transcribe", provider)
    assert send(client, "voice", headers=HEADERS, content=synthetic_voice()).json() == {"state": "failed_retryable"}
    for action in ("retry", "status", "retry"):
        assert send(client, action, headers=HEADERS).json() == {"state": "undeliverable"}
    assert len(calls) == 2
    assert not list(page_media.Submission(root, "pal", ID).runtime.glob("audio.*"))


def test_rate_refusal_allocates_no_receipt_bookkeeping(lodge, monkeypatch):
    client, root, _ = lodge
    monkeypatch.setattr(page_media, "RATE_LIMIT", 1)
    assert send(client, "photo", headers=HEADERS, content=picture()).json() == {"state": "delivered"}
    runtime = root / page_media.RUNTIME
    before = set(runtime.rglob("*"))
    for number in range(10, 18):
        key = f"{number:02x}" * 16
        blocked = send(client, "photo", key=key, headers=HEADERS, content=picture())
        assert blocked.status_code == 429
        assert send(client, "retry", key=key, headers=HEADERS).json() == {"state": "missing"}
    assert set(runtime.rglob("*")) == before



def test_deferred_failure_notice_uses_budget_when_swept(lodge, monkeypatch):
    client, root, wake = lodge
    monkeypatch.setattr(page_media, "RATE_LIMIT", 1)
    original_admit = page_media.inbox.Store.admit

    def interrupted(store, sender, *args, **kwargs):
        if sender == "page-media-failure":
            raise page_media.inbox.Unavailable("test interruption")
        return original_admit(store, sender, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(page_media.inbox.Store, "admit", interrupted)
        result = send(client, "voice", headers=HEADERS, content=synthetic_voice())
        assert result.status_code == 503
    assert send(client, "photo", key="15" * 16, headers=HEADERS, content=picture()).json() == {"state": "delivered"}
    page_media.sweep(root)
    assert len(rows(root)) == len(wake) == 1
    page_media._accepted.clear()
    page_media.sweep(root)
    page_media.sweep(root)
    assert len(rows(root)) == len(wake) == 2
    assert len(page_media._recent(root, "pal")) == 1


@pytest.mark.parametrize(("kind", "status", "state"), [
    (OSError, 503, "undeliverable"),
    (page_media.InvalidMedia, 422, "rejected"),
])
def test_failed_receipts_are_bounded_and_expire(lodge, monkeypatch, kind, status, state):
    client, root, _ = lodge
    monkeypatch.setattr(page_media, "RECEIPT_LIMIT", 2, raising=False)
    assert send(client, "photo", headers=HEADERS, content=picture()).json() == {"state": "delivered"}
    delivered = page_media.Submission(root, "pal", ID)
    receipt = delivered.receipt.read_bytes()
    stored_bytes = page_media._usage(root)

    def fail(*_args, **_kwargs):
        raise kind("synthetic decoder failure")

    monkeypatch.setattr(page_media, "_decode", fail)
    first, second, next_key = "21" * 16, "22" * 16, "23" * 16
    for key in (first, second):
        response = send(client, "photo", key=key, headers=HEADERS, content=b"fixture")
        assert response.status_code == status
        assert send(client, "status", key=key, headers=HEADERS).json() == {"state": state}
    failures = [page_media.Submission(root, "pal", key).failed_receipt for key in (first, second)]
    assert page_media._usage(root) == stored_bytes + sum(path.stat().st_size for path in failures)
    assert page_media._receipt_count(root) == 2
    assert send(client, "photo", key=first, headers=HEADERS, content=b"other").status_code == 409
    assert send(client, "photo", key=next_key, headers=HEADERS, content=b"fixture").status_code == 507

    later = time.time() + page_media.AUDIO_TTL + 1
    monkeypatch.setattr(page_media.time, "time", lambda: later)
    page_media.sweep(root)
    for key in (first, second):
        assert send(client, "status", key=key, headers=HEADERS).json() == {"state": "missing"}
    assert delivered.receipt.read_bytes() == receipt
    assert send(client, "photo", headers=HEADERS, content=picture()).json() == {"state": "delivered"}
    assert send(client, "photo", key=next_key, headers=HEADERS, content=b"fixture").status_code == status



@pytest.mark.parametrize("ledger_data", [b"unreadable JSON", b"[32503680000]"])
def test_transcription_budget_recovers_after_invalid_or_future_ledger(tmp_path, ledger_data, monkeypatch):
    ledger = tmp_path / page_media.VOICE_BUDGET
    ledger.parent.mkdir(parents=True)
    ledger.write_bytes(ledger_data)
    monkeypatch.setattr(page_media, "VOICE_RATE_LIMIT", 1)
    page_media._reserve_voice_attempt(tmp_path)
    stamps = json.loads(ledger.read_text())
    assert len(stamps) == 1 and 0 <= time.time() - stamps[0] < page_media.RATE_WINDOW
    with pytest.raises(page_media.RateLimited):
        page_media._reserve_voice_attempt(tmp_path)


@pytest.mark.parametrize(("problem", "status", "state"), [
    (page_media.InvalidMedia, 422, "rejected"),
    (OSError, 503, "undeliverable"),
])
def test_failed_uploads_charge_recipient_before_another_decode(lodge, monkeypatch, problem, status, state):
    client, root, _ = lodge
    monkeypatch.setattr(page_media, "RATE_LIMIT", 2)
    calls = []

    def fail(_kind, body, _destination, **_kwargs):
        calls.append(body)
        raise problem("synthetic validation failure")

    monkeypatch.setattr(page_media, "_decode", fail)
    for key in ("a1" * 16, "a2" * 16):
        response = send(client, "photo", key=key, headers=HEADERS, content=b"fixture")
        assert response.status_code == status
    blocked = send(client, "photo", key="a3" * 16, headers=HEADERS, content=b"fixture")
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == str(page_media.RATE_WINDOW)
    assert calls == [b"fixture", b"fixture"]
    assert page_media._receipt_count(root) == 2
    assert send(client, "photo", key="a1" * 16, headers=HEADERS, content=b"fixture").json() == {"state": state}
    assert calls == [b"fixture", b"fixture"]
    assert send(client, "photo", name="nunu", key="a4" * 16, headers=HEADERS, content=b"other recipient").status_code == status


def test_sweep_expires_unreadable_failed_receipts_only_after_retention(lodge):
    client, root, _ = lodge
    assert send(client, "photo", headers=HEADERS, content=picture()).json() == {"state": "delivered"}
    delivered = page_media.Submission(root, "pal", ID).receipt
    data = delivered.read_bytes()
    old = page_media.Submission(root, "pal", "a1" * 16).failed_receipt
    fresh = page_media.Submission(root, "pal", "a2" * 16).failed_receipt
    old.parent.mkdir(parents=True)
    for path in (old, fresh):
        path.write_bytes(b"invalid JSON")
    expired = time.time() - page_media.AUDIO_TTL - 1
    os.utime(old, (expired, expired))
    page_media.sweep(root)
    assert not old.exists()
    assert fresh.exists()
    assert delivered.read_bytes() == data



def test_already_admitted_non_tunnel_host_uses_request_scheme(monkeypatch):
    monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_hostname", lambda: "")
    monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_url", lambda: "")
    host = "tool.localhost"
    assert server_app._allowed_http_hostname(host)
    request = server_app.Request({"type": "http", "scheme": "http", "path": "/",
                                  "headers": [(b"host", b"tool.localhost:8878")]})
    assert server_app._page_origin(request) == "http://tool.localhost:8878"


def test_direct_authority_cannot_be_supplied_through_an_unrelated_listener(lodge):
    client, root, _ = lodge
    host = "100.64.65.10:8878"
    response = send(client, "photo", headers={
        "Host": host, "Origin": f"http://{host}", "X-Forwarded-Host": host,
    }, content=picture())
    assert response.status_code == 403
    assert not (root / page_media.RUNTIME).exists()


def test_smaller_photo_reservation_allows_upload_with_twenty_megabytes_free(lodge, monkeypatch):
    client, root, _ = lodge
    monkeypatch.setattr(page_media, "STORAGE_BYTES", page_media.RECEIPT_RESERVE + 20_000_000)
    response = send(client, "photo", headers=HEADERS, content=picture())
    assert response.json() == {"state": "delivered"}
    assert len(rows(root)) == 1


def test_lodge_usage_scan_is_cached_across_submissions(lodge, monkeypatch):
    client, root, _ = lodge
    scan = page_media._usage
    monkeypatch.setattr(page_media, "STORAGE_BYTES", page_media.RECEIPT_RESERVE + 15_010_000)
    calls = []

    def record_scan(directory):
        calls.append(directory)
        return scan(directory)

    monkeypatch.setattr(page_media, "_usage", record_scan)
    for key in ("33" * 16, "34" * 16):
        assert send(client, "photo", key=key, headers=HEADERS, content=picture()).json() == {"state": "delivered"}
    assert calls == [root]



def test_configured_tunnel_uses_https_origin_after_tls_termination(lodge, monkeypatch):
    monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_hostname", lambda: "")
    monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_url", lambda: "https://lodge.example")
    tunnel = TestClient(server_app.app, base_url="http://lodge.example")
    assert send(tunnel, "photo", headers={"Origin": "http://lodge.example"}, content=picture()).status_code == 403
    accepted = send(tunnel, "photo", headers={"Origin": "https://lodge.example"}, content=picture())
    assert accepted.json() == {"state": "delivered"}


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [False, True])
async def test_disabled_inbox_sweep_only_runs_when_feedback_exists(lodge, monkeypatch, stored):
    _, root, _ = lodge
    (root / "woltspace.json").write_text('{"inbox":{"enabled":false}}')
    if stored:
        (root / page_media.RUNTIME).mkdir(parents=True)
    calls = []

    async def wait(seconds):
        assert seconds == 60
        raise asyncio.CancelledError

    monkeypatch.setattr(page_media, "sweep", calls.append)
    monkeypatch.setattr(server_app.asyncio, "sleep", wait)
    with pytest.raises(asyncio.CancelledError):
        await server_app._maintain_page_media()
    assert calls == ([root] if stored else [])



@pytest.mark.parametrize("address", ["192.168.42.5", "100.64.65.10", "[fd00::5]"])
def test_matching_lan_listener_does_not_admit_control_plane_host(lodge, address):
    direct = TestClient(server_app.app, base_url=f"http://{address}:8878")
    response = direct.get("/settings/session-expiry")
    assert response.status_code == 403
    assert response.json() == {"error": "untrusted request host"}
