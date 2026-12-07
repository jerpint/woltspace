# Woltspace 0.6.2

Python **0.6.2** is a patch on the 0.6 line. The separately distributed
**@woltspace/tui remains at 0.6.0**; no npm release is required.

A lodge on 0.6.0 or 0.6.1 moves with a plain `woltspace update`. lodge.db
gains new tables and one new column; nothing is removed. Going back to 0.6.1
afterwards takes one manual step, described under
[Going back to 0.6.1](#going-back-to-061). Coming from 0.5? Read the
[0.6.0 notes](https://github.com/jerpint/woltspace/releases/tag/v0.6.0) and
the migration guide, `container/migrations/v0.6.0.md`, first.

## Teams

Teams are off until `woltspace.json` has `"teams": {"discovery": true}`.

- **Team rosters.** The lodge stores each team's name, members and one lead.
  A wolt sees a short **Your teams** summary when a session starts, and
  `woltspace inbox teams` lists its current teams. Backups keep the rosters
  (#709).
- **The Teams page.** The Lodge lists each team with its lead and members.
  **Message team** sends one message to every member who can take it and
  says who got it and why anyone didn't. The owner can create and edit
  teams, and keep a threaded room per team; a room post can stay quiet or
  wake the lead, chosen members or the whole team. One send reaches at most
  eight members (#712).
- **A folder for each team.** Each team gets `<wolts_dir>/teams/<slug>/` with
  its brief (`TEAM.md`), memory, site and files. A deleted team's folder is
  archived, never deleted. `teams` is now a reserved wolt name. A new
  `woltspace-teams` skill tells wolts how to work in their team's folder
  (#722).
- **Message a team from Neovim.** In wolts.nvim, Alt+w lists teams after the
  open wolts; picking one sends to the whole team and reports `sent to n of m`
  (#715).

## Mail and sessions

- **Mail addressed to a session reaches that session.** With several sessions
  of one wolt awake, the first one to fetch took the message, so an answer
  written in one conversation could arrive in another. A message can now
  name its session: only that session takes it, and a stopped session is
  resumed for the owner's message (or a fresh one is started), with a line
  that says so (#713).
- **An owner's message resumes an orphaned session.** After a lodge restart, a
  session marked orphaned is resumed when its owner writes to it, as a
  stopped one already was, instead of starting a fresh conversation (#718).
- **One session on another engine or model.** `woltspace session spawn <wolt>
  --harness <h> --model <m>`, the `/new` picker in chats and the new-session
  routes start a single session on another engine or model, without editing
  `wolt.json`. The session keeps that choice when resumed; the next ordinary
  session uses the wolt's default again. An invalid engine or model is
  refused instead of falling back to Claude (#721).

## Connectors

- **An unknown command gets an answer.** A command the lodge doesn't have now
  gets "I don't know /name. /help lists the commands." Before, it raised an
  error and the owner heard nothing (#716).
- **Folder connectors can learn the sender's session.** A connector that
  declares `sender_session` receives the writer's session name on outgoing
  messages (#714).

## The lodge

- **`woltspace status` shows the version** that answered, and `--json` has a
  `version` field. In a source checkout, `woltspace --version` reads
  `pyproject.toml` instead of a stale hard-coded value (#720).
- **`woltspace status` shows the tunnel watcher.** When the public tunnel is
  down, status says whether it is restarting (and when it tries next) or has
  stood down (and why) (#711).
- **A wolt's hat.** `PATCH /wolts/{name}/settings` takes `{"look": {"hat":
  "<id>"}}` and stores it in the wolt's own `wolt.json`, so apps can draw it.
  See `docs/wolt-look.md` (#723).
- **Back to the wolt from a session.** The session page has a "← <wolt>"
  button to the wolt's sessions, and the lodge link is now a home icon (#726).
- **Schedule a wolf** sits above the scheduled wolves, so it is in reach on a
  long list (#724).

## Contributing

- **A `woltspace-contribute` skill** ships with every wolt: where to clone
  (`wolt/drafts/woltspace`), how to keep tests away from the live lodge, and
  how to open a clean PR. `CONTRIBUTING.md` is updated to match, and PRs get
  a template that starts with a plain-language **For humans** section (#727).

## Upgrade notes

```sh
woltspace update
```

Native upgrades stop and restart the control plane while preserving tmux
sessions. A container lodge rebuilds from the host with
`woltspace rebuild --version 0.6.2`.

After upgrading, verify the lodge is healthy:

```sh
woltspace status
```

### Going back to 0.6.1

0.6.2 marks lodge.db so that 0.6.1 refuses to open it ("lodge.db needs
schema >= 10"). Without that mark, 0.6.1 would ignore which session a message
is for and could hand it to another session of the same wolt.

To go back anyway, stop the lodge (`woltspace stop`), then run these two
statements against `<wolts_dir>/.space/lodge.db` before installing 0.6.1:

```sql
UPDATE inbox_messages SET session = NULL WHERE state = 'queued' AND session IS NOT NULL;
UPDATE meta SET value = '6' WHERE key = 'min_schema';
```

The first turns mail still waiting for a particular session into ordinary
mail for its wolt; the second lifts the mark. 0.6.1 then opens the file and
leaves the team tables alone. Upgrading again sets the mark again.

The known issues listed in the 0.6.0 notes still apply.
