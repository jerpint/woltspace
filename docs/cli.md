# The `woltspace` command

What each command is for, and which copy of it you are using. Options are not repeated here: every command
prints them with `--help` after its last word, for example `woltspace session send --help`.

## Which `woltspace` you are using

| Where | What it can do |
| --- | --- |
| Your own machine, native lodge | everything below but "The Docker launcher" |
| A session of a native lodge | the same |
| Your own machine, Docker lodge | "The Docker launcher", and `session`, `wolt`, `app`, `auto`, `status`, `tui` |
| A session of a Docker lodge | `session`, `status`, `app`, `wolt`, `auto`, `inbox`, `tui`, `wolf`, `flags`, `access` |

In a session of a Docker lodge, call the rest by its full path, `/usr/local/bin/woltspace`: for example
`/usr/local/bin/woltspace creature list`. Starting, stopping and updating a Docker lodge belong to your own
machine. More: [Native and container](native-and-container.md).

## Run the lodge

| Command | What it does |
| --- | --- |
| `start`, `stop`, `restart` | run the lodge in the background, stop it, or both ([restart](updates.md#restart)) |
| `status` | whether it runs, where, and its connectors; in a Docker session, the list of sessions instead |
| `serve` | run it in this terminal, to watch or debug it |
| `doctor` | check what this machine is missing |
| `paths` | where the data and the install are |
| `update` | look for a release and install it ([updates](updates.md)) |
| `connector restart NAME` | restart one connector alone |
| `flags` | every switch, whether it is on, and what set it |
| `tui` | the [terminal cockpit](https://github.com/jerpint/woltspace/blob/main/tui/README.md) |

## Sessions and messages

| Command | What it does |
| --- | --- |
| `session list` | sessions; `--alive` for running ones |
| `session spawn WOLT` | start a session, with the first message on stdin; `--harness` and `--model` count for this session only |
| `session send WOLT_OR_SESSION` | send a message, read from stdin |
| `session describe` | give your session a title and a one-line summary |
| `session board` | what this wolt's other sessions are doing |
| `session hold` | keep a session up while a task runs ([holds](../container/skills/hold/SKILL.md)) |
| `inbox fetch`, `ack`, `release` | read waiting mail, and say you have it or give it back |
| `inbox send`, `status`, `history`, `teams` | send mail, see what became of it, read old mail, list your teams |
| `auto grant`, `revoke`, `list` | let a wolt work in one folder without asking |

## Wolts and apps

| Command | What it does |
| --- | --- |
| `wolt set` | a wolt's engine and model ([switching models](switching-models.md)) |
| `wolt archive`, `unarchive`, `archived` | put a wolt away, bring it back, list those put away |
| `wolt delete` | remove an archived wolt for good |
| `creature list`, `add`, `rm`, `assign` | [custom creatures](custom-creatures.md) |
| `app start`, `stop`, `restart`, `logs` | run one of the lodge's apps, or read its log |
| `app access` | who can open each app, what is in the way, and how to change it ([apps](../container/skills/apps/SKILL.md#who-can-open-an-app)) |
| `app share` | invite people to an app by email, or take them off |
| `app keeper` | give an app to another wolt |
| `wolf list`, `add`, `set`, `rm`, `run`, `runs` | [scheduled jobs](../container/skills/wolf/SKILL.md) |
| `seed create`, `inspect`, `install` | [share wolts](colony-seeds.md) |

## Settings and data

| Command | What it does |
| --- | --- |
| `transcription show`, `set`, `clear` | who writes down voice notes ([voice](voice.md)) |
| `speech show`, `set`, `clear` | who speaks for your wolts ([voice](voice.md)) |
| `access setup`, `show`, `set`, `clear` | the login in front of a Cloudflare tunnel; `setup` reads the values from Cloudflare, and a new setting waits 10 minutes for a sign-in that proves it ([Cloudflare](../container/skills/cloudflare/SKILL.md)) |
| `whatsapp setup` | set up [WhatsApp](whatsapp-agent-platform.md) in a private terminal |
| `dig grant`, `list`, `revoke`, `connect` | [work on another machine](digging.md) |
| `backup`, `restore`, `restore-sessions` | [backup](backup.md) |
| `db show TABLE` | read one table of the lodge's own records; it changes nothing |

`container-entrypoint` is what the Docker image runs. It is not for people.

## The Docker launcher

The `woltspace` script at the root of the repository runs a Docker lodge from your own machine.

| Command | What it does |
| --- | --- |
| `init` | set up a new lodge, or connect to wolts you already have |
| `start`, `stop` | start or resume the container, or remove it; your wolts stay on disk |
| `build` | build the image; it is used after the next stop and start |
| `rebuild` | build the image and restart on it |
| `shell` | a shell in the container |
| `chat` | Claude Code in the container; with `--session NAME`, a wolt's running session |
| `logs` | follow the container's log |
| `backup` | a copy of the container and your wolts; `--bundle` makes it one file |

`woltspace update` does not update a Docker lodge. Use `rebuild` with the release you want.
