"""Worker entry point for byte-based attachment validation."""

import json
import math
import resource
import sys
import warnings
from io import BytesIO

PHOTO_OUTPUT_BYTES = 15_000_000


def normalize_photo(source, destination):
    import pillow_heif
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = 40_000_000
    warnings.simplefilter("error", Image.DecompressionBombWarning)
    pillow_heif.register_heif_opener(thumbnails=False, depth_images=False, aux_images=False)
    with Image.open(source, formats=("JPEG", "PNG", "HEIF", "WEBP")) as image:
        # Pillow exposes JPEGs with MPF auxiliary images, including phone HDR
        # gain maps, as MPO. Keep only the primary JPEG's pixels.
        if image.format == "MPO":
            image.seek(0)
        elif getattr(image, "n_frames", 1) != 1:
            raise ValueError("invalid frame count")
        if image.width * image.height > Image.MAX_IMAGE_PIXELS:
            raise ValueError("invalid dimensions or frame count")
        if image.format == "HEIF" and image.get_format_mimetype() not in {"image/heif", "image/heic"}:
            raise ValueError("invalid HEIF format")
        oriented = ImageOps.exif_transpose(image)
        alpha = "A" in oriented.getbands() or "transparency" in oriented.info
        pixels = oriented.convert("RGBA" if alpha else "RGB")
        pixels.info.clear()
        output_format = "PNG" if alpha else "JPEG"
        pixels.save(destination, format=output_format)
    return "png" if alpha else "jpg"


def _voice_format(data):
    if data[4:8] == b"ftyp":
        return "mov", "aac", "m4a"
    if data.startswith(b"OggS"):
        return "ogg", "opus", "ogg"
    if data.startswith(b"\x1a\x45\xdf\xa3") and b"\x42\x82\x84webm" in data[:4096]:
        return "matroska", "opus", "webm"
    if len(data) >= 10 and data.startswith(b"ID3"):
        tag_size = sum((byte & 0x7f) << shift for byte, shift in zip(data[6:10], (21, 14, 7, 0), strict=True))
        footer_size = 10 if data[3] == 4 and data[5] & 0x10 else 0
        offset = 10 + tag_size + footer_size
        data = data[offset:offset + 2]
    if len(data) >= 2 and data[0] == 255 and data[1] & 0xe0 == 0xe0 and data[1] & 0x06 == 0x02:
        return "mp3", "mp3", "mp3"
    raise ValueError("unsupported voice container")


def validate_voice(source):
    import av
    from av.stream import Disposition

    data = source.read(20_000_001)
    if len(data) > 20_000_000:
        raise ValueError("recording too large")
    container, codec, extension = _voice_format(data)
    # Pass an in-memory file and permit no external I/O protocols or MOV data
    # references. This is validation only; the Lodge's adapter transcribes.
    options = {"protocol_whitelist": "pipe", "format_whitelist": container,
               "codec_whitelist": "aac,opus,mp3", "probesize": "1000000",
               "analyzeduration": "5000000", "threads": "1"}
    if container == "mov":
        options["enable_drefs"] = "0"
    try:
        with av.open(BytesIO(data), mode="r", format=container, options=options) as recording:
            audio = recording.streams.audio
            allowed = {"mp3", "mp3float"} if codec == "mp3" else {codec}
            if (len(audio) != 1 or audio[0].codec_context is None or audio[0].codec_context.name not in allowed
                    or any(not (s.disposition & Disposition.attached_pic)
                           for s in recording.streams.video)
                    or (recording.duration or 0) > 600 * av.time_base):
                raise ValueError("invalid voice stream")
            start = None
            end = None
            duration = 0
            for packet in recording.demux(audio[0]):
                if not packet.size:
                    continue
                ticks = packet.duration
                if packet.pts is None or not packet.time_base or ticks is None or ticks <= 0:
                    raise ValueError("unknown packet duration")
                timestamp = packet.pts * packet.time_base
                packet_duration = ticks * packet.time_base
                packet_end = timestamp + packet_duration
                start = timestamp if start is None else min(start, timestamp)
                end = packet_end if end is None else max(end, packet_end)
                duration += packet_duration
                if max(end - start, duration) > 600:
                    raise ValueError("recording exceeds ten minutes")
            if start is None or end is None:
                raise ValueError("empty voice stream")
    except av.FFmpegError:
        raise ValueError("invalid voice stream") from None
    return {"format": extension, "codec": codec, "duration_s": math.ceil(max(end - start, duration))}


def remux_video(source, destination):
    """Copy one H.264/HEVC track and at most one AAC track into a fresh file.

    No decoding. Only the chosen streams' packets are copied: no container,
    stream or QuickTime mdta metadata, so location and device keys stay behind.
    The duration comes from packet timestamps, never from the header.
    """
    import av

    data = source.read(20_000_001)
    if len(data) > 20_000_000:
        raise ValueError("clip too large")
    if data[4:8] != b"ftyp":
        raise ValueError("unsupported video container")
    output_format = "mov" if data[8:12] == b"qt  " else "mp4"
    options = {"protocol_whitelist": "pipe", "format_whitelist": "mov,mp4,m4a,3gp,3g2,mj2",
               "codec_whitelist": "h264,hevc,aac", "enable_drefs": "0", "probesize": "5000000",
               "analyzeduration": "5000000", "threads": "1"}
    try:
        with av.open(BytesIO(data), mode="r", format="mov", options=options) as clip:
            video = [s for s in clip.streams.video]
            audio = [s for s in clip.streams.audio]
            # Timed metadata and other data tracks (phone location among them) are dropped.
            if (len(video) != 1 or len(audio) > 1
                    or video[0].codec_context is None or video[0].codec_context.name not in ("h264", "hevc")
                    or any(a.codec_context is None or a.codec_context.name != "aac" for a in audio)):
                raise ValueError("invalid video streams")
            chosen = [*video, *audio]
            with av.open(destination, mode="w", format=output_format) as output:
                streams = {}
                for stream in chosen:
                    copy = output.add_stream_from_template(stream)
                    copy.metadata.clear()
                    streams[stream.index] = copy
                output.metadata.clear()
                spans = {}
                for packet in clip.demux(*chosen):
                    if packet.size == 0:
                        continue
                    ticks = packet.duration
                    if packet.pts is None or not packet.time_base or ticks is None or ticks <= 0:
                        raise ValueError("unknown packet duration")
                    start = packet.pts * packet.time_base
                    end = start + ticks * packet.time_base
                    first, last, total = spans.get(packet.stream.index, (start, end, 0))
                    span = (min(first, start), max(last, end), total + ticks * packet.time_base)
                    spans[packet.stream.index] = span
                    # Each stream and the whole presentation (an offset track widens it).
                    whole = (min(first for first, _, _ in spans.values()),
                             max(last for _, last, _ in spans.values()))
                    if max(span[1] - span[0], span[2], whole[1] - whole[0]) > 60:
                        raise ValueError("clip exceeds sixty seconds")
                    packet.stream = streams[packet.stream.index]
                    output.mux(packet)
            if video[0].index not in spans:
                raise ValueError("empty video stream")
    except av.FFmpegError:
        raise ValueError("invalid video") from None
    whole = (max(last for _, last, _ in spans.values()) - min(first for first, _, _ in spans.values()))
    duration = max(whole, *(max(last - first, total) for first, last, total in spans.values()))
    return {"format": output_format, "video": video[0].codec_context.name,
            "audio": "aac" if audio else None, "duration_s": math.ceil(duration)}


if __name__ == "__main__":
    try:
        if sys.argv[1] == "photo":
            resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
            resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
            resource.setrlimit(resource.RLIMIT_FSIZE, (PHOTO_OUTPUT_BYTES, PHOTO_OUTPUT_BYTES))
            verdict = {"extension": normalize_photo(sys.stdin.buffer, sys.argv[2])}
        elif sys.argv[1] == "video":
            resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
            resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
            resource.setrlimit(resource.RLIMIT_FSIZE, (24 * 1024**2, 24 * 1024**2))
            resource.setrlimit(resource.RLIMIT_NPROC, (8, 8))
            verdict = remux_video(sys.stdin.buffer, sys.argv[2])
        else:
            resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
            resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
            resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
            resource.setrlimit(resource.RLIMIT_NPROC, (8, 8))
            verdict = validate_voice(sys.stdin.buffer)
    except ImportError:
        sys.exit(2)
    except (OSError, ValueError, SyntaxError, OverflowError, Warning):
        print('{"invalid":true}')
        sys.exit(1)
    print(json.dumps(verdict, separators=(",", ":")))
