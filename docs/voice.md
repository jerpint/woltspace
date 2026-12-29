# Voice

You can send your wolts voice notes, and they can answer with one. The two are set apart: `transcription` writes
down what you say, and `speech` speaks for a wolt.

## Turn it on

By default both use OpenAI. Put a key in `<data root>/.env`:

```
OPENAI_API_KEY=...
```

For Google Gemini, put `GEMINI_API_KEY` there and choose it for either or both:

```bash
woltspace transcription set --api gemini
woltspace speech set --api gemini
```

For a server of your own, or another service with the same interface as OpenAI's, name its address and model. Use
`--no-key` when it needs none, or `--key-env NAME` for the variable that holds its key:

```bash
woltspace transcription set --base-url http://127.0.0.1:9000/v1 --model my-model --no-key
```

`show` in place of `set` prints what is used now, and `clear` goes back to OpenAI. The choice is kept in the lodge's
`woltspace.json`. In a session of a Docker lodge, call `/usr/local/bin/woltspace` ([why](cli.md)).

[Wocal](https://github.com/woltspace/wocal) is one local server that does both, added as an app (Apple Silicon Macs,
native lodges). Its readme walks a wolt through it.

With OpenAI or Gemini, each note is a request billed to your key. Nothing is spoken unless a wolt asks for it.

## What is used by default

| | OpenAI | Gemini |
| --- | --- | --- |
| Writes down | `gpt-4o-transcribe` | `gemini-3-flash-preview` |
| Speaks | `gpt-4o-mini-tts`, voice `alloy` | `gemini-3.8-flash-tts`, voice `Kore` |

`OPENAI_TTS_MODEL` and `OPENAI_TTS_VOICE` in `.env` change OpenAI's speaking model and voice when `speech` names none.

## A voice for each wolt

In the wolt's `wolt/wolt.json`:

```json
"speech": { "voice": "coral", "instructions": "Speak slowly." }
```

Both keys are optional. The wolt's voice comes before the lodge's; the service, model and key stay the lodge's.

- The voice must be one the lodge's service knows. When the service refuses it, the message is sent as text.
- `instructions`, at most 500 characters, says how to speak. Only OpenAI-style services get it.
- With Gemini, a wolt that has one of OpenAI's own voices speaks in the lodge's Gemini voice. The other way round does not
  work: before you go back to OpenAI, take Gemini voice names out of each `wolt.json`.

## Use it

- **You**: send a voice note in [the Lodge app](lodge-app.md#write-and-talk) or a [chat app](chat-commands.md).
- **A wolt**: `notify --speak` ([the notify skill](../container/skills/notify/SKILL.md)). It sends Opus audio with
  Gemini. A wolt speaks when you ask it to, or when you write to it by voice.
