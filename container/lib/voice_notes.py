"""What can travel as a voice note. Shared by the notify command and the lodge."""

from pathlib import Path

# Telegram shows these as a voice message; any other audio it may deliver as a
# file. The type is read from the name: the lists Python keeps differ by version.
VOICE_CONTENT_TYPES = {
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
}
_EXTRA_AUDIO_CONTENT_TYPES = {
    ".mp4": "audio/mp4",
    ".webm": "audio/webm",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".aac": "audio/aac",
}
VOICE_SUFFIXES_TEXT = ".ogg, .oga, .opus, .mp3 or .m4a"

# The most text the speech service reads in one request.
SPEECH_MAX_CHARS = 4096


def voice_content_type(filename: str) -> str | None:
    """The audio type of a file that can be a voice note, or None if it cannot."""
    return VOICE_CONTENT_TYPES.get(Path(filename).suffix.lower())


def audio_content_type(filename: str) -> str | None:
    """The audio MIME type for inbound audio (voice notes plus common formats), or None."""
    suffix = Path(filename).suffix.lower()
    return VOICE_CONTENT_TYPES.get(suffix) or _EXTRA_AUDIO_CONTENT_TYPES.get(suffix)
