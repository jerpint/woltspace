# Woltspace 0.6.3

Python **0.6.3** is a patch on the 0.6 line. The separately distributed
**@woltspace/tui remains at 0.6.0**; no npm release is required.

A lodge on 0.6.x moves with a plain `woltspace update`. lodge.db is not
changed: no new tables, columns or schema mark. Coming from 0.5? Read the
[0.6.0 notes](https://github.com/jerpint/woltspace/releases/tag/v0.6.0) and
the migration guide, `container/migrations/v0.6.0.md`, first.

## Before you update: wolts on OpenCode

Woltspace now drives **OpenCode 2** only. OpenCode 2 changed its command
line and server API, and 0.6.3 speaks the new ones. On a native lodge
(installed with `uv tool`), a wolt on OpenCode cannot start new sessions
until OpenCode 2 is installed. OpenCode 2 ships under a new npm name, and it
installs the same `opencode` command, so remove the old package first:

```sh
npm uninstall -g opencode-ai
npm install -g @opencode/cli@2.4.5
opencode --version   # opencode v2.4.5
```

Installing `@opencode/cli` while `opencode-ai` is still there fails with a
file-exists error and leaves OpenCode 1 in place. 2.4.5 is the version this
release was checked against; OpenCode 2 has changed its server API between
releases, so prefer that exact version. In a container check, OpenCode 2.4.5
listed the sessions made with 1.x and picked up its stored login; resuming
a 1.x conversation under 2.4.5 was not tested.

- **Claude and Codex wolts:** nothing to do.
- **Pi wolts:** nothing to do. Every flag and extension hook Woltspace uses is
  the same on Pi 1.8.0, which this release was checked against.
- **Hermes wolts:** nothing to do.
- **Container lodges:** the image installs OpenCode 2.4.5, Pi 1.8.0 and
  Hermes Agent 0.19.0 itself. Rebuild with `woltspace rebuild --version 0.6.3`.

## Harnesses

- **OpenCode 2.** Sessions start, resume and receive inbox hints over
  OpenCode 2's new server API. A hint that arrives mid-turn is steered into
  the running turn. Multi-line messages keep their line breaks (#733).
- **Pi and Hermes in the container image.** A Pi or Hermes wolt in a
  container used to exit at once because neither was installed. The image now
  installs both, pinned (#733).
- **Hermes gets its opening prompt.** On the path that runs Hermes' `--tui`
  front end, a new Hermes session never received its opening prompt. It now
  does (#733).

## Chats and mail

- **A new chat starts with your message.** When you open a new one-wolt chat
  in the Lodge app with a message, the message is queued for the new session
  before it wakes, so the wolt answers what you wrote instead of greeting you
  first. This needs the inbox on and a Lodge app that supports it; other
  chats work as before (#732).
- **A late notice can't pull a chat back to an old session.** After you
  switch a chat to another session, a delayed notice from the old one no
  longer moves the chat back, with a Lodge app that supports it (#732).
- **A warning that could not be sent is retried.** If the lodge restarts
  while a message waits for a session that has ended, the warning to the
  sender could be lost because its connector was not connected yet. It is now
  kept and sent once the connector is back, for up to 24 hours, when the
  inbox is on. Retries live in a small file of their own,
  `.space/inbox-outcome-retry.sqlite3`, which never holds message text (#736).

## Lodge settings

- **Teams work without an owner address.** With no
  `WOLTSPACE_TEAMS_OWNER_HOST` set, **Create team**, **Team settings** and
  team rooms always answered "forbidden". They now work for anyone who can
  use the Lodge page. With an owner address set, nothing changes (#719).
- **`WOLTSPACE_PUBLIC_TUNNEL` means one thing everywhere.** `true` in any case
  turns the public tunnel on; `false` or an empty value turns it off; any
  other value is off, with a warning at startup. An exported value beats the
  lodge's `.env`. `woltspace status` and the container's boot output now
  report what the server actually does. Before, `True` opened a tunnel that
  the container reported as disabled. The defaults are unchanged: off for a
  native lodge, on in a container (#738).
- **See the lodge's on/off flags in one place.** Settings has a read-only
  **Flags** tab, and `woltspace flags` (`--json` for machines) prints the same
  report. It lists eight lodge-wide flags (inbox, native hints, teams
  discovery, conversation log, session archive, public app sharing, the Teams
  owner gate and the public tunnel) with each one's state, where it came from
  and a short note when a value is not understood. It never shows a raw value.
  Nothing can be changed from it, and how the lodge reads each flag is
  unchanged. When the lodge is not running, `woltspace flags` reads this shell
  instead and says so (#739).

## Upgrade notes

```sh
woltspace update
```

Native upgrades stop and restart the control plane while preserving tmux
sessions. A container lodge rebuilds from the host with
`woltspace rebuild --version 0.6.3`. On a native lodge with OpenCode wolts,
install OpenCode 2 first (above).

After upgrading, verify the lodge is healthy:

```sh
woltspace status
```

### Going back to 0.6.2

lodge.db needs nothing: 0.6.2 opens it as is. Two things to know:

- A new chat's first message that is still waiting when you go back is tied
  to a session that 0.6.2 does not know how to start. To hand any such
  message to its wolt as ordinary mail, stop the lodge (`woltspace stop`) and
  run this against `<wolts_dir>/.space/lodge.db` before installing 0.6.2:

  ```sql
  UPDATE inbox_messages SET session = NULL WHERE state = 'queued' AND key LIKE 'fresh-chat:%';
  ```

- 0.6.2 ignores `.space/inbox-outcome-retry.sqlite3`; warnings still in it
  are not sent. You can delete the file.

OpenCode wolts need OpenCode 1 again on 0.6.2
(`npm uninstall -g @opencode/cli && npm install -g opencode-ai`).

The known issues listed in the 0.6.0 notes still apply.
