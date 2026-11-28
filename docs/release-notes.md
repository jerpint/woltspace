# Woltspace 0.6.0

Python **0.6.0**, with **@woltspace/tui 0.6.0**.

0.6 is a new release line. A plain `woltspace update` on 0.5 stays on 0.5:
move to 0.6 by naming it with `--version 0.6.0`, after reading "Changes to
know about" and the migration guide, `container/migrations/v0.6.0.md` (your
wolts read it for you when you ask them to update). Take a backup first: a
lodge that has started 0.6 cannot be opened by 0.5 again.

These notes describe 0.6 as a whole, compared with 0.5.25. If you ran a
release candidate, "Since 0.6.0rc5" is the only new part.

## Since 0.6.0rc5

- **The lodge keeps its database locks under a burst of messages.** Every
  write to the lodge database used to open and close the file by hand,
  which silently drops the process's locks on it. A burst of wolt-to-wolt
  messages could then end in "disk I/O error", stop waking the wolt, and
  in rare cases lose a message that had been reported as queued. The file
  is no longer opened by hand. A wake that reserved a session it then
  cannot reach also no longer waits forever: it brings the wolt up another
  way (#690).

## What's new

- **Messages: an inbox for every agent, off by default.** Chat connectors,
  wolt-to-wolt messages and terminal sends can queue into a durable per-agent
  inbox, and a waker tells the agent through its engine's own input path
  instead of pasting into a live session. The owner sees waiting mail,
  read-only, in the pill on each wolt's site and at `/inbox`. Turn it on in
  `woltspace.json` with `"inbox": {"enabled": true}`; with it off every path
  behaves as before (#643).
- **Permission levels Ask, Auto and Bypass.** "Auto" now means each engine's
  own automatic mode, and the old skip-every-check behaviour is named
  "Bypass". The CLI has `--policy`, the TUI a level picker, and
  `woltspace.json` can set a lodge-wide default with
  `"sessions": {"default_execution_policy": "..."}`. A lodge default of Auto
  needs no per-wolt grant: setting it is the owner's consent for the whole
  lodge, new wolts included; Bypass still needs the wolt's grant. Codex
  passes the level to its app-server on start and on resume (#652, #675,
  #676, #678).
- **Slack is a chat connector, like Telegram.** One DM with an active wolt:
  `/wolt` and `/new` switch, a reply under a wolt's message goes to that
  wolt, and voice notes, images, files, the dog and the inbox work as on
  Telegram. See "Changes to know about" before upgrading a lodge that uses
  Slack (#670).
- **WhatsApp, opt-in.** The Connectors page can set up WhatsApp through the
  Agent Platform: the key is entered in a private terminal, and the
  connector serves one configured creator, with the same commands, pickers
  and inbox as the other chat connectors (#683).
- **Antigravity, experimental.** A new engine runs Google's Antigravity
  (`agy`) in its own terminal, using the machine's Antigravity login. It
  starts in Ask, resumes its exact conversation, and is off unless you pick
  it (#682).
- **Your first message waits while you pick a wolt.** On every chat
  connector, a message sent with no wolt chosen is held for up to 10 minutes
  and delivered once to the wolt you pick (#671).
- **A session can answer the chat its owner is talking to it from.** When
  the owner routes a chat into a session (a reply to one of its messages,
  say), `notify` to that chat is no longer refused as someone else's (#668).
- **A wolt sees what its other sessions are doing.** A new session starts
  with a short board of its wolt's other live and recent sessions, with the
  title and line each wrote with `woltspace session describe`. `woltspace
  session board` prints it at any time. A wolt only ever sees its own
  sessions (#677).
- **Keep every session: an opt-in session archive.** With
  `"sessions": {"archive": true}` in `woltspace.json`, the lodge keeps a copy
  of every engine session file in `.space/session-archive/`, can send it
  encrypted to its backup bucket, list it, restore it byte for byte, and
  delete one session on purpose. Woltspace never writes to any engine's
  settings (#680).
- **Conversation history, opt in.** A lodge can keep a bounded archive of the
  inbox mail it admitted and the text `notify` sent, so an agent can read its
  own past conversation as context. It needs the inbox too:
  `"conversation_log": {"enabled": true}`. See
  [docs/conversation-history.md](https://github.com/jerpint/woltspace/blob/main/docs/conversation-history.md)
  (#657).
- **A Neovim client, wolts.nvim.** Pick a wolt and a session and it opens in a
  split beside your code; send a selection with a question. See
  `nvim/README.md` (#653, #656, #665).
- **Updates stay on the installed release line.** `woltspace update` installs
  a newer patch on your line; a newer line is a migration you choose with
  `--version` (#655).
- **The TUI is 0.6.0.** Same code as 0.5.4; the version moves so a 0.6 lodge
  stops telling it to upgrade. It still works with 0.5 lodges.

## Changes to know about

- **This release changes the lodge database in a way 0.5 cannot read.**
  Starting 0.6 rewrites every stored session's permission record (0.5's
  "auto" becomes "bypass"), and from then on 0.5.x refuses to open the lodge.
  Installing 0.5.25 again does not undo it: going back means restoring the
  backup you took before upgrading.
- **Ask now really asks.** A new Claude session on Ask starts in manual mode
  even if Claude's own default is auto, and on the host that is the default
  for a wolt without a grant. Set the lodge default to `auto` to keep auto
  mode. Existing sessions keep running as they did.
- **Slack changes shape, and its app needs one reinstall.** Slack is now one
  flat DM instead of one thread per session, and the "Agent View" status is
  gone. Slack keeps `/apps` for itself, so the apps list is `/wapps`; inside a
  thread type `!wolt`, `!new` or `!help`. The `channels.slack` settings are
  unchanged, but the Slack app gains the `commands` and `files:read` scopes
  and drops `assistant:write`: update its scopes and reinstall it once (#670).
- **Turning the inbox on: restart running sessions.** A session gets the
  inbox's hooks when it starts, so sessions already running when you turn
  the inbox on are not woken by it. Every session started after works.
- **No Inbox tab in the lodge sidebar.** Waiting mail shows in the pill on
  each wolt's site, and the page still opens at `/inbox` (#688).
- **Stopping an app only stops that app.** The lodge checks that a saved
  process really is the app before stopping or keeping it; if it can't tell,
  it touches nothing and says so (#687).
- **Pre-releases never become the Latest release** on GitHub (#654).
- **The container's `version-check` helper is gone**; the update notice and
  `woltspace update --check` cover it (#654).
- **Sessions start from a folder whose path has a space** (#659).

## Known issues

- A session that fails right after an inbox launch can leave its launch marker
  behind, so the next launch of that agent waits for it.
- Archiving a wolt that still has queued mail leaves its mailbox in place, and
  it cannot be deleted from the lodge yet.

## Upgrade notes

The migration guide, `container/migrations/v0.6.0.md`, walks a wolt through
these steps with you. In short: take a backup first, with the release you
are leaving, and keep it until you are sure you are staying on 0.6:

```sh
woltspace backup --tag pre-0.6
woltspace update --version 0.6.0
```

Native upgrades stop and restart the control plane while preserving tmux
sessions. A container lodge rebuilds from the host with
`woltspace rebuild --version 0.6.0`.

To go back to 0.5.25, stop the lodge, reinstall 0.5.25 and start it from
the backup. `woltspace restore` unpacks into a new folder and prints the exact
`WOLTSPACE_WOLTS_DIR=... woltspace start` line to boot from it; anything that
happened on 0.6 after the backup stays in the old folder:

```sh
woltspace stop
uv tool install --force woltspace==0.5.25
woltspace restore woltspace-backup-pre-0.6.tar.gz
```

After upgrading, verify the lodge is healthy:

```sh
woltspace status
```
