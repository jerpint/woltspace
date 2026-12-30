---
name: notify
description: Push a message, a file or a voice note to the user from inside a session, in the Lodge app, Telegram, Slack, WhatsApp or another connected chat.
---

# Notify — Push Messages to the User

Sessions can send messages back to the user at any time. Use this when you finish something worth reporting, hit a blocker that needs input, or find something the user should know about mid-task.

## Usage

```bash
# Default: the chat this session belongs to, else its own new chat in the Lodge
notify <<'WOLTSPACE_NOTIFY_7F3A91C2'
your message here
WOLTSPACE_NOTIFY_7F3A91C2

# A named chat, on any connector: phone (the Lodge app), telegram, slack, whatsapp, ...
notify --to CONNECTOR:ROUTE <<'WOLTSPACE_NOTIFY_4D8E20B1'
your message here
WOLTSPACE_NOTIFY_4D8E20B1

# In the Lodge app, your own chat with the owner: the route is your wolt's name
notify --to phone:YOUR_WOLT_NAME <<'WOLTSPACE_NOTIFY_A6C195E4'
your message here
WOLTSPACE_NOTIFY_A6C195E4
```

`--telegram CHAT_ID` and `--slack CHANNEL` are older spellings of
`--to telegram:CHAT_ID` and `--to slack:CHANNEL`. Both still work.

Use a fresh random suffix in the delimiter for every message, and quote the
opening delimiter exactly as shown. Put the closing delimiter on a line by
itself. Never paste the bare closing delimiter on its own line into the message
body, because that would end the heredoc early. A single-quoted heredoc passes
its body literally: the shell does not expand backticks, `$()`, variables,
quotes, or other metacharacters.

`notify` accepts no message argument. This keeps message text out of the shell
command itself on every harness.

## Send a file

```bash
notify --file wolt/sparks/weekly-update.html <<'WOLTSPACE_NOTIFY_7F3A91C2'
Weekly update is ready. Open the attached page.
WOLTSPACE_NOTIFY_7F3A91C2
```

`--file PATH` sends one file to the same chat the message goes to.
`PATH` is absolute or relative to the current directory. On Telegram the file
arrives as a document with your message as its caption; a message too long for
a caption arrives first, and the file follows it. On Slack the file lands in
the DM with your message as its comment. The Lodge app shows it in the chat (the
`lodge-app` skill says how each kind looks). WhatsApp carries text only: the send
is refused, so send the words alone.

Telegram reads an audio file's name. One ending in `.ogg`, `.oga` or `.opus`
arrives as a voice note, and one ending in `.mp3` or `.m4a` as audio in
Telegram's player. If Telegram will not take it that way (an `.ogg` that is not
Opus, say), it arrives as a plain file. Any other name is a document.

- One file per call, up to 50 MB. Send several files with several calls.
- A file goes only to this lodge's own chats: the chat your session was started
  from, your own wolt's chats in the Lodge app, a Telegram chat in
  `TELEGRAM_ALLOWED_USERS`, or the Slack channel in `SLACK_NOTIFY_CHANNEL`. Your own chat always works. To any other chat the
  send is refused and nothing goes out; send text there. On a lodge with no
  `SLACK_NOTIFY_CHANNEL`, a file reaches Slack only from a session that was
  started in Slack.
- `--file PATH` goes before or after the route flags, so you can add it to the
  heredoc Woltspace generates for a reply.
- An HTML page must be one self-contained file, with its styles, scripts and
  images inlined. Nothing it links to on disk travels with it.
- Keep engine credentials out of attachments. The file filter blocks `.env`,
  known Claude and Codex credential paths, anything in an `.ssh` folder except
  public keys (`*.pub`), `known_hosts`,
  `authorized_keys` and `config`, SSH private keys by name (`id_rsa`,
  `id_ed25519` and the like) wherever they are, files ending in `.pem`, `.key`,
  `.p12` or `.pfx`, `.netrc`, `.git-credentials` and `.pgpass`, AWS
  `credentials` and `config`, password vaults (`.kdbx` and the like), and
  anything in the lodge's `.space` folder (chat history, sessions, tunnel
  state; to send back a photo the human uploaded, copy it into your wolt's
  folder first). A link to
  one of them under another name is refused too. A Keynote deck also ends in
  `.key`: export it to PDF and send that.
- The message may be empty when a file is attached.

A large file takes as long to send as it takes to upload, so let the command
finish. If it times out, do not send again without checking: the lodge may
still be delivering the file, and a second send would give the user two.

On Slack the app needs the `files:write` scope. Without it the send fails with
a message that names the scope; tell the user, and send the text on its own.

## Send a voice note

```bash
notify --speak <<'WOLTSPACE_NOTIFY_5C3E81D7'
The build is green. I pushed nothing yet.
WOLTSPACE_NOTIFY_5C3E81D7
```

`--speak` has the lodge read your message aloud and send the audio to the same
chat the message goes to. On Telegram the user gets a voice note with
your message as its caption; a message too long for a caption arrives first,
and the voice note follows it. On Slack the audio lands in the DM as a
file, with your message as its comment. In the Lodge app it is a voice note.

Use it when the user spoke to you (their message starts with `[voice message]`)
or asked for a spoken answer, and the answer is short. Send anything long or
technical as text.

- Write for the ear: plain sentences, no markdown, no lists, no code, no paths
  or links. A few sentences is right. 4096 characters is the hard limit: a
  longer message is refused, not cut.
- The lodge says your words only, not your name in front of them and not the
  reply footer.
- `--voice PATH` sends audio you already have as a voice note: a file ending in
  `.ogg` (Opus), `.oga`, `.opus`, `.mp3` or `.m4a`, up to 50 MB. It is the way
  to ask for a voice note and be told when Telegram cannot make it one. With
  `--file` the same audio still arrives, as a plain file if need be, and you
  are not told which. Any other audio (`.wav`, say) goes with `--file`, as a
  document.
- One of `--file`, `--voice` and `--speak` per call. Like `--file`, the voice
  flags go before or after the route flags.
- Like a file, a voice note and a spoken message go only to the lodge's own
  chats. Another chat gets text only, and nothing is spoken for it.
- If the speech service fails (the lodge tries it twice), the lodge sends your
  words as text with a short "voice note failed" line, and `notify` says
  `the lodge sent the text instead`. The user has your words; do not send them
  again.
- If it fails, send the same message again as text. The error says why: no
  key for the speech service in the lodge's `.env`, the audio was too large, or the
  user has voice messages blocked. If it says the text was delivered, the user
  already has your words; do not send them twice.
- The text of the message goes to the lodge's speech service: OpenAI by
  default, or Google Gemini, or a server on this machine, as the owner chose with
  `woltspace speech set`. With OpenAI or Gemini each `--speak` is a request billed
  to the lodge's key.
- You can have your own voice: `speech` in your `wolt/wolt.json`. How, and which
  names work with which service: `$WOLTSPACE_DIR/docs/voice.md`.

Speech takes a few seconds to make, more for a long message, so let the command
finish here too. If it times out, check before you send the text: the lodge may
still be delivering the voice note.

## Explicit routing

When your session receives a message from a chat, the prepended context includes the routing info you need. It looks like this:

```
[slack message from human, channel=D0123ABCDE]: hey do the thing
Reply by replacing YOUR_REPLY in this exact single-quoted heredoc, then run it:
notify --slack D0123ABCDE <<'WOLTSPACE_NOTIFY_4D8E20B1'
YOUR_REPLY
WOLTSPACE_NOTIFY_4D8E20B1
```

```
[telegram message from human, chat_id=98765432]: hey do the thing
Reply by replacing YOUR_REPLY in this exact single-quoted heredoc, then run it:
notify --telegram 98765432 <<'WOLTSPACE_NOTIFY_A6C195E4'
YOUR_REPLY
WOLTSPACE_NOTIFY_A6C195E4
```

**Use the exact heredoc from the prepended context and replace only `YOUR_REPLY`.**
Woltspace generates a fresh delimiter every time. This ensures the message stays
literal and goes to the chat it came from;
you do not need to load this skill merely to reply.

## When to use it

- Task finished → tell the user what got built and where to find it
- Something interesting found mid-task → don't wait until the end
- Blocked and need input → ask directly instead of silently stalling
- Long-running work → check in periodically so the user isn't polling

## Examples

```bash
# Task done
notify <<'WOLTSPACE_NOTIFY_08D741BE'
playlist built — 12 tracks, Karkwa + kin. https://open.spotify.com/playlist/xyz
WOLTSPACE_NOTIFY_08D741BE

# Blocked
notify <<'WOLTSPACE_NOTIFY_B2A563F9'
hit a rate limit on Spotify API — should I retry in 30s or skip?
WOLTSPACE_NOTIFY_B2A563F9

# To a named Slack DM or channel
notify --to slack:D0123ABCDE <<'WOLTSPACE_NOTIFY_94C8D130'
done — PR opened at github.com/...
WOLTSPACE_NOTIFY_94C8D130

# To a named Telegram chat
notify --to telegram:98765432 <<'WOLTSPACE_NOTIFY_E70A249C'
found the bug, fix pushed
WOLTSPACE_NOTIFY_E70A249C
```

## How it works

`notify` hands the message to the lodge, which sends it through the connector and answers when it is out.

With a route flag it goes to that chat. Without one it goes to the first of these that applies:

1. The chat your session was started from.
2. Your session's own chat in the Lodge. The Lodge opens it on your first message, and the user's answer there comes back to this session. This applies once the user has written in the Lodge, or when no Telegram is set up.
3. Telegram's first allowed user: when the Lodge is not running or refuses the message, when the user has never written in the Lodge, or when `woltspace.json` has `"notify": {"default": "telegram"}`.
