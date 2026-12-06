# Unreleased

- Migration 10 changes the inbox database format. Back up the lodge before updating. To return to an older build, restore the pre-migration backup.

# Woltspace 0.6.1

Python **0.6.1** is a patch on the 0.6 line. The separately distributed
**@woltspace/tui remains at 0.6.0**; no npm release is required.

Nothing changes on disk and there is no migration: a lodge on 0.6.0 moves
with a plain `woltspace update`. Coming from 0.5? Read the
[0.6.0 notes](https://github.com/jerpint/woltspace/releases/tag/v0.6.0) and
the migration guide, `container/migrations/v0.6.0.md`, first.

## Chats

- **A chat stays on its conversation.** When the session a chat was talking
  to can no longer be resumed, the lodge starts a fresh conversation with the
  same wolt and says so, instead of dropping the message into another live
  session of that wolt. A session that is only busy is kept, and you are
  asked to send the message again in a moment (#700).
- **`/sessions` can switch a chat.** Each live session in the list has a 💬
  button that moves the chat onto it, on purpose. With the inbox on, a late
  wake result moves a chat only if the chat is still where it was when the
  message came in (#700).
- **Voice notes and files reach a chat routed into the sender's session.**
  A reply that named its chat explicitly (`notify --to <connector>:<chat>`)
  could send text but had its files and voice notes refused, even when the
  chat was on that same session. Both go through now; a chat routed to a
  different session is still refused (#701).

## Connectors

- **Restart one connector without restarting the lodge.**
  `woltspace connector restart <name>`, and a Restart button on each
  connector on the Connectors page, restart that connector alone: the lodge,
  its sessions and every other connector stay up. The connector comes back
  with its code and settings as they are on disk, and one that had given up
  after repeated crashes starts clean. The page also lists connectors beyond
  Telegram, Slack and WhatsApp. Turning a connector on or off is still a
  lodge restart (#692).
- **A connector can hand in a message as a wolt's, not the owner's.** For a
  connector that runs chats with more than one wolt in them: a message event
  may carry `from_wolt`, and the wolt that reads it is told the words are
  another wolt's, not its human's. Such a message is plain text only: it is
  never a command or a selection, never chooses or holds a wolt, never goes
  to the dog, and is not queued at a person's priority. The lodge's
  `welcome` now lists `features`, and a connector must not send `from_wolt`
  to a lodge that does not list it. See `docs/connectors.md` (#705).

## Engines

- **Antigravity runs in the container.** The image now includes `agy`, and
  a wolt in a container lodge can use it as its engine. The container has no
  keyring, so the sign-in is kept as a file in the lodge's data folder and
  survives rebuilds; it is left out of backups like the other engines'
  logins. Sign in once from the host (`docs/adding-a-harness.md` has the
  command). The container offers Bypass only: Auto's terminal sandbox is
  untested there. Rebuild the image to get it (#704).
- **Antigravity: Auto and Bypass on the host.** Native Antigravity sessions
  can start in Auto or Bypass as well as Ask, through the same grants, lodge
  default and TUI picker as the other engines. The settings are passed to
  that process only; the engine's own settings file is never changed (#693).
- **Antigravity sessions are archived.** With `"sessions": {"archive": true}`,
  Antigravity transcripts, artifacts and conversation databases are kept
  like the other engines' sessions, and can be listed, restored and deleted
  the same way (#695).
- **A Claude session that hits an API error is not re-woken in a loop.**
  With mail waiting, a turn that ended on an API error (a rate limit, for
  one) was woken again at once, into the same error. The next wake now
  waits 30 seconds, doubling for each failure in a row up to 15 minutes, and
  the first normal turn clears the wait. Mail is delayed, never dropped
  (#703, #697).

## The lodge

- **A busy lodge stays stoppable.** On a lodge with many sessions,
  `woltspace restart` could fail with "stop failed" or "lodge state is
  'starting'" while the lodge was healthy and only slow to answer. Health is
  now read patiently before a lodge is called "starting", and listing
  sessions no longer holds up every other request (#696).
- **`woltspace doctor` warns about a leftover database temp file.** A crash
  at the exact moment a lodge first creates its database can leave an empty
  hidden file in `.space/`. It is harmless; doctor now lists it, with the
  command to remove it once the lodge is stopped. Doctor itself deletes
  nothing (#698).

## Neovim

- **Open a wolt's site from wolts.nvim.** `:Wolts site`, `<leader>Ws` or
  Alt+g shows the wolt list and opens the picked wolt's site in the browser.
  The lodge key is never put in the address. Container lodges need
  `site = true` in the plugin's setup first, and `keys = false` leaves Alt+g
  free (#706).

## Upgrade notes

```sh
woltspace update
```

Native upgrades stop and restart the control plane while preserving tmux
sessions. A container lodge rebuilds from the host with
`woltspace rebuild --version 0.6.1`.

After upgrading, verify the lodge is healthy:

```sh
woltspace status
```

The known issues listed in the 0.6.0 notes still apply.
