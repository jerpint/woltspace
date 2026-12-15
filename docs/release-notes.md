# Woltspace 0.6.5

Python **0.6.5** is a patch on the 0.6 line. The separately distributed
**@woltspace/tui remains at 0.6.0**; no npm release is required.

**This release moves Woltspace to the new UI: the Lodge is now the home
page.** A lodge on 0.6.x moves with a plain `woltspace update`. lodge.db is
not changed. A lodge that installed the Lodge app on the side has a few steps
in `container/migrations/v0.6.5.md`; every other lodge has nothing to do.
Coming from 0.5? Read the
[0.6.0 notes](https://github.com/jerpint/woltspace/releases/tag/v0.6.0) and
the migration guide, `container/migrations/v0.6.0.md`, first.

## The new UI: the Lodge is home

- **The lodge's address opens the Lodge.** The Lodge (a chat with each wolt,
  on a phone or a wide screen) used to be installed on the side, at an
  address of its own. It now ships with Woltspace as a bundled connector and
  opens at `/`, with nothing to set up. The earlier home page is at
  `/classic`, unchanged: settings, connectors, wolves, teams and the terminal
  are where they were. `"channels": {"phone": {"enabled": false}}` turns the
  Lodge off and gives `/` back to the earlier home (#757).
- **The Lodge does what the old home did:** an app's controls (start, stop,
  restart, share, logs), a wolt's earlier sessions with resume, making a
  wolt, archiving one and bringing it back. What was read is kept by the
  lodge, so a second device no longer shows every chat as unread (#757).
- **A chat's terminal opens in the chat**, as the chat's other face, and over
  the chat on a phone (#757).
- **Install Lodge.** The page offers to install itself as an app with its own
  window and icon (#764).
- **Chats and Sessions are two tabs.** Chats is the conversation list, and
  each row shows its session or `/rename` title. Sessions lists every running
  session in the lodge: IWCL helpers, terminals, crons and connectors
  (#767, #792).
- **Who is at work is real.** The working creature under a chat follows the
  wolt's session, not a five-minute guess (#766).
- **A wolt's site runs live inside the Lodge**, and selecting a line on a
  site offers to take it to a chat (#776, #782).
- **Lodge groups:** an owner message that names no wolt reaches every member,
  not only the lead. An @mention still reaches only the wolts it names (#791).
  A wolt can send a file, picture or voice note into a group it is in (#786).
- A new look, tidier buttons and drawers, and less code (#760, #762, #765,
  #768, #781).

### One thing to know about addresses

The Lodge now shares the lodge's address with wolt sites and apps. A script
on such a page could already use the lodge's control routes; it can now also
reach chat history and send messages in the owner's name. Serving sites and
apps from their own address is the lasting fix, and is a separate change.

## Sessions, mail and connectors

- **Idle time is yours to choose.** `sessions.idle_timeout_seconds` takes any
  whole number of hours, from one hour up, instead of a menu of four (#785).
- A wolt can send files and voice notes to its own Lodge chat with
  `notify --to phone:<wolt>` (#783).
- **Wolf retries a cron's first model call once** when the provider answers
  429 or 5xx, then tells the owner, instead of sitting idle for an hour
  (#789).

## Harnesses

- **Antigravity:** each wolt gets its own `.gemini` home, and its existing
  chats are copied there once at container start (#788). A cold-start session
  woken by mail no longer times out at 15 seconds or reports a false
  "not ready" (#784).

## Apps and security

- **App dev servers bind to 127.0.0.1**, and Vite is bumped past
  CVE-2026-140097 (#790).

## Neovim

- **wolts.nvim moved** to its own repository,
  [woltspace/wolts.nvim](https://github.com/woltspace/wolts.nvim), with its
  history. It gained a lodge apps dropdown (#787, #794).

## Upgrade notes

- Phones that used the side-installed Lodge add it to the home screen again
  from the lodge's own address, and turn notifications on again there.
  Chats, files and keys in `.space/phone/` are kept as they are. See
  `container/migrations/v0.6.5.md`.
- Going back to 0.6.4 needs no step for lodge.db. A lodge that retired its
  side install would need it again to keep the Lodge.
