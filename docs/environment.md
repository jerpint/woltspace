# Environment variables

Every variable woltspace owns lives in the `WOLTSPACE_*` namespace. Everything
else on this page belongs to somebody else — a harness, a chat platform, a
cloud provider — and is consumed under the name that platform gave it.

Nothing in the platform reads an environment variable by hand. Reads go through
one helper, mirrored for the two import regimes:

- `src/woltspace/envvars.py` — the `woltspace` package
- `container/lib/env_compat.py` — the flat container runtime tree

```python
from env_compat import get_env          # or: from .envvars import get_env
wolts_dir = Path(get_env("WOLTSPACE_WOLTS_DIR", "/workspace/wolts"))
```

`get_env` prefers the canonical name and falls back to the pre-namespace one.
`export_both` fills in the other spelling of every renamed pair on its way to a
child process. Both are covered by `test/test_env_namespace.py`, which also
asserts the two copies of the helper have not drifted.

Shell and JavaScript do the same thing inline —
`${WOLTSPACE_WOLTS_DIR:-${WOLTS_DIR:-/workspace/wolts}}`,
`process.env.WOLTSPACE_WOLT_DIR || process.env.WOLT_DIR`.

**How thoroughly this is enforced.** For python, a test walks every module and
extensionless `container/bin/` script and fails on any direct read of a legacy
name — writes are exempt, since those are the both-name exports. Shell and
JavaScript get a weaker contract, because `$WOLT_NAME` in bash is the same
syntax whether the value came from the environment or from an assignment three
lines up, and `WOLT_NAME` in JS is the same token in `process.env.WOLT_NAME` as
in a `const`. Telling a read from a local would take dataflow analysis, so
instead those files must never name a legacy variable *alone*: the canonical
name has to appear in the same file, which is what the fallback shape and the
both-name exports already produce. A new script reading only the old spelling
fails; a new script reading the old spelling *next to* the new one does not.
Migration guides and `migrations/*.sh` are exempt — they are the record of what
a released version did, and rewriting them would falsify history.

---

## Legacy names

The unprefixed names below are still honoured everywhere, and everything that
spawns a child exports **both** spellings, so a wolt skill or tool written
against `$WOLT_NAME` keeps working untouched.

| canonical | legacy name still honoured |
|---|---|
| `WOLTSPACE_WOLTS_DIR` | `WOLTS_DIR` |
| `WOLTSPACE_WOLT_DIR` | `WOLT_DIR` |
| `WOLTSPACE_WOLT_NAME` | `WOLT_NAME` |
| `WOLTSPACE_WOLT_SESSION` | `WOLT_SESSION` |

**Sunset:** legacy names are honoured until 1.0, then removed. A process that
relies on one prints a single line to stderr at startup naming what to change:

```
deprecated env var WOLTS_DIR — use WOLTSPACE_WOLTS_DIR (legacy names honored until 1.0)
```

Once per process, not once per read, and only when the legacy name is doing
real work — a legacy name sitting beside its canonical twin (which is what
every both-name export produces) is silent.

**Where both names are exported:** `RuntimeLayout.apply_environment` in
`src/woltspace/layout.py`, the connector plans in `src/woltspace/channels.py`,
the control-plane launch in `src/woltspace/lifecycle.py`,
`build_environment` in `src/woltspace/container_entrypoint.py`,
`_SESSION_ENV_KEYS` and `_launch_command` in
`container/lib/session_runtime.py`, `switch_wolt` in `container/bot/core.py`,
`container/bin/run-session.sh`, and the `docker run` / `docker exec` argument
lists in the host `woltspace` launcher.

---

## The lodge and the wolt

| name | purpose | consumed where | default |
|---|---|---|---|
| `WOLTSPACE_WOLTS_DIR` | The data root — every wolt, plus `.space/` platform state. The one host mount in container mode. | `layout.py`, `container/lib/paths.py`, `sessions.py`, `wolts.py`, `sites.py`, `apps.py`, `harnesses.py`, `server/config.py`, the bot adapters, the creatures, the host launcher | `~/.woltspace/wolts` native, `/workspace/wolts` in the container |
| `WOLTSPACE_WOLT_DIR` | The active wolt's home directory. Where its `.env`, memory, site and sparks live. | `server/config.py`, `container/bot/core.py`, the bot adapters, `container/bin/gh-app-token`, `tui/src/tui-service.js`, `container/cron/digest.mjs` | the data root natively; `/workspace/wolt` in the container |
| `WOLTSPACE_WOLT_NAME` | The active wolt's name — the wolt this process belongs to. Also the sender identity a wolt posts under. Exported into every session, cron and worktree shell, so it is *never* an instruction about which wolt to create: see `WOLTSPACE_INIT_WOLT_NAME`. | `container_entrypoint.resolve_wolt_name`, `server/config.py`, `container/bot/core.py`, the bot adapters, `container/bin/notify`, `container/bin/woltspace`, the host launcher | unset (resolved from `woltspace.json`, else the first wolt on disk) |
| `WOLTSPACE_WOLT_SESSION` | Which session this process is. How `notify` and `push-view` route a message back to the chat that asked for it. | `container/bin/notify`, `container/bin/push-view`, `container/bin/woltspace` | unset (falls back to the tmux session name, then `main`) |
| `WOLTSPACE_WOLT_HOME` | The wolt home a harness wrapper should treat as `$HOME`. Set per session so credentials and harness config stay inside the wolt. | `container/bin/wclaude`, `wcodex`, `wopencode` | derived from `$PWD` under the data root |
| `WOLTSPACE_HOME_DIR` | The resolved `$HOME` a harness wrapper exports, with the XDG directories under it. | `container/bin/wclaude`, `wcodex`, `wopencode` | derived from `WOLTSPACE_WOLT_HOME` |
| `WOLTSPACE_WORKDIR` | The working directory a session was spawned in. | exported by `container/bin/run-session.sh` for the session's own tools | the session's registry `dir` |

## The install and the control plane

| name | purpose | consumed where | default |
|---|---|---|---|
| `WOLTSPACE_DIR` | The install root — the source checkout or the wheel's `_bundle`. A value naming a directory that is no longer an install is ignored in favour of the one actually running. | `layout.resolve_install_root`, `server/config.py`, `container/lib/session_runtime.py`, the host launcher | the running install |
| `WOLTSPACE_HOST` | Bind address for the control plane. Rewritten into a dialable form for anything a child connects to. | `layout.py`, `container/creatures/wolf.py` | `127.0.0.1` |
| `WOLTSPACE_PORT` | Control-plane port. `PORT` is honoured as a second-choice source. | `layout.py`, the host launcher's port publish | `7777` |
| `WOLTSPACE_API` | The full endpoint of the control plane that owns this process. The one address every child is told, so a second instance talks to itself rather than to the first. | `container/bin/notify`, `push-view`, `container/bin/woltspace`, `tui/src/api.js` | stamped from host + port |
| `WOLTSPACE_PYTHON` | The exact Python interpreter running the control plane. Platform helpers and sessions inherit it so an older ambient macOS `python3` cannot load platform code. | `layout.py`, `session_runtime.py`, `container/bin/session-reg`, `container/bin/woltspace-python` | `sys.executable` |
| `WOLTSPACE_DEFAULT_HARNESS` | Installer hint for a fresh lodge's first harness choice. Any registered harness is accepted; it never overrides a choice already recorded. | `server/state.py`, `server/app.py`, `doctor.py` | unset (show the first-run question) |
| `WOLTSPACE_STARTER_SEED` | Local colony-seed directory or Git URL to install once when an empty lodge completes its first harness choice. Set `none` to disable the starter. Installation needs network access when the source is remote; failure is recorded without blocking onboarding. | `server/state.py`, `woltspace.seed.install_seed` | latest `main` of `jerpint/woltspace-starter-lodge` (unpinned) |
| `WOLTSPACE_URL` | Explicit API base for the terminal cockpit, ahead of `WOLTSPACE_API`. | `tui/src/api.js` | unset |
| `WOLTSPACE_ISOLATION` | `host` or `external` — whether this runtime owns its own home, and which harness-launch path applies. | `layout.py`, `container/lib/runtime_context.py`, `server/app.py`, the harness wrappers | `host` natively, `external` in the container |
| `WOLTSPACE_ENTRYPOINT` | Truthy only in the process launched as the platform entrypoint. A guest — a stray `serve`, a smoke test, an agent poking around — must not claim the data root, the tunnel, or the bot token. | `layout.is_entrypoint`, every connector plan in `channels.py` | unset (guest) |
| `WOLTSPACE_INSTANCE_ID` | Identifies one control plane, so tunnel state and ownership records can say who wrote them. | `supervisor.py`, `server/app.py`, `server/tunnel.py` | assigned per start |
| `WOLTSPACE_ALLOW_SHARED_DATA_ROOT` | Opt out of the refusal to start a second control plane on a data root another one already owns. | `doctor.py` | unset (refuse) |
| `WOLTSPACE_CONFIG` | Another place for the connector settings file. See "The two settings files" below. | `src/woltspace/config.py` | `<data root>/.space/platform/config.json` |
| `WOLTSPACE_DIG_SSH_CONFIG` | The SSH config file `woltspace dig` uses. See `docs/digging-v0.md`. | `src/woltspace/dig.py` | ssh's own |
| `WOLTSPACE_BACKUP_AGE_RECIPIENT` | An age public key. When set, `woltspace backup` writes one `.tar.gz.age` encrypted to it, `.env` files and `config.json` inside; `age` must be on `PATH` or the backup fails. See `docs/backup.md`. | `src/woltspace/backup.py` | unset (plain archive, secrets withheld) |

## Connectors and surfaces

| name | purpose | consumed where | default |
|---|---|---|---|
| `WOLTSPACE_PUBLIC_TUNNEL` | Whether to run a tunnel at all. With a Cloudflare token and URL it runs the named, Access-gated tunnel; with neither it runs a throwaway public URL. `true` in any case turns it on; `false` or empty turns it off; any other value is off, with a startup warning. An exported value, even empty, beats the data root's `.env`. The launcher decides once and hands the server an explicit `true` or `false`. | `tunnel_flag.py` (the rule), `server/tunnel.py`, `supervisor.py`, `lifecycle.py`, `container_entrypoint.py`, the `woltspace` launcher | `false` for a server started directly; a new lodge seeds `false` in `.env`; an existing container lodge without the key keeps the launcher's `true` until 0.7; `false` natively |
| `WOLTSPACE_ALLOWED_HOSTS` | Extra host names the lodge answers to, besides localhost and its tunnel, e.g. a Tailscale name. Exact names, comma separated; wildcards are ignored. An app turned on for these names answers there at its own port. See `docs/tailscale.md`. | `server/app.py` | unset |
| `WOLTSPACE_SITE_SHELL` | The menu and built-in pages on every wolt's site. See `container/skills/site/SKILL.md`. | `container/lib/site_shell.py` | on |
| `WOLTSPACE_PAGE_LODGE_CHAT` | `false` turns off "Ask in thread" on site pages for the whole lodge. See `docs/lodge-app.md`. | `container/lib/site_shell.py` | on, once `page_lodge_chat.enabled` is |
| `WOLTSPACE_TEAMS_OWNER_HOST` | The only address where team rooms and settings can be used, by its verified owner. See `docs/web-pages.md`. | `server/teams_owner.py` | unset |
| `WOLTSPACE_TUI_BIN` | Path to the terminal cockpit binary. | `src/woltspace/tui.py` | resolved from `PATH` |
| `WOLTSPACE_WOLF` | Enable or disable the cron scheduler connector. | `channels.py` | enabled for the entrypoint |
| `WOLTSPACE_VULTURE` | Enable or disable the session reaper connector (closes idle sessions, cleans up dead ones). | `channels.py` | enabled for the entrypoint |
| `WOLTSPACE_SHARING_ENABLED` | Whether apps may be given public tunnels. Fresh lodges seed `false` in `.env`. | `container/lib/apps.py` | on (`false` in new-lodge `.env`) |
| `WOLTSPACE_USER` | Display name for the human in the cockpit. `HUMAN_NAME` is honoured as a second-choice source. | `tui/src/ui/App.js` | the OS username |
| `WOLTSPACE_TMUX_BIN` | `tmux` binary, for a host that keeps it somewhere unusual. | `container/lib/runtime_context.py`, `session_runtime.py` | `tmux` |
| `WOLTSPACE_PS_BIN` | `ps` binary, same reason. | `container/lib/runtime_context.py`, `container/lib/tunnel.py` | `ps` |

### The two settings files

Some settings are not variables but keys in a file. `woltspace flags` shows what each one is now.

`<data root>/woltspace.json` is read each time it is needed. The defaults below apply when a key is missing. A new
lodge, native or Docker, gets a file with the inbox, its native hints and teams on, 8 hours before an idle session
rests, and `auto` for what sessions may do:

| key | what it does | default |
|---|---|---|
| `inbox.enabled` | the lodge inbox: mail waits for a wolt | off |
| `inbox.native_hints` | tell a running session through its engine's own hooks that mail waits | off |
| `teams.discovery` | the Teams page, and wolts knowing their teams | off |
| `conversation_log.enabled` | keep a history of messages (`docs/conversation-history.md`) | off |
| `page_lodge_chat.enabled` | "Ask in thread" on site pages (`docs/lodge-app.md`) | off |
| `sessions.idle_timeout_seconds` | when an idle session rests, in whole hours; `null` is never | one day |
| `sessions.default_execution_policy` | what new sessions may do without asking: `prompt`, `auto` or `bypass` | the runtime's own |
| `sessions.archive` | keep every session's transcript (`docs/backup.md`) | off |
| `transcription`, `speech` | who hears and who speaks (`docs/voice.md`) | OpenAI |

`<data root>/.space/platform/config.json` holds the connectors, under `channels.NAME`: `enabled`, and what each
one needs to log in. A change applies after `woltspace restart`. It holds tokens, so keep it private.

## Host launcher and image build

These are read by the host `woltspace` bash launcher and the Dockerfile — not
by the platform runtime.

| name | purpose | consumed where | default |
|---|---|---|---|
| `WOLTSPACE_CONTAINER` | Container name to operate on, for running more than one lodge. | the host launcher, `tui/src/attach.js` | `woltspace`, hash-suffixed for a custom data root |
| `WOLTSPACE_CONTAINER_HOME` | The per-wolt `$HOME` the container image builds. Containers are the only isolation mode that owns a home outright, so harness credentials sit at a fixed path rather than wherever `$HOME` points. | `server/config.py` | `/home/node` |
| `WOLTSPACE_IMAGE` | Docker image to run. The desktop app pulls and runs it. The host launcher builds and tags the image locally under this name (with its `woltspace.node_sudo` label), and inspects and runs that tag; an exported published name such as `woltspace/woltspace:latest` therefore gets a local build under it. A second lodge on one machine sets both `WOLTSPACE_CONTAINER` and `WOLTSPACE_IMAGE`, or a build for one lodge retags the other's image. For the launcher, one image reference (a letter or digit, then letters, digits, `.` `_` `-` `:` `/` `@`); read from the launching shell only. | `desktop/src-tauri/src/docker.rs`, the host launcher | the published image (desktop), `woltspace` (launcher) |
| `WOLTSPACE_PUBLISH_HOST` | Host address the container's port is published on. Defaults to `127.0.0.1`, keeping the lodge off the local network and behind host firewalls; set `0.0.0.0` or a specific interface IP such as a Tailscale address in the launching shell to publish beyond loopback. Read from the launching shell only. | the host launcher | `127.0.0.1` |
| `WOLTSPACE_DOCKER_NETWORK` | Docker network the container joins, e.g. one whose only way out is an egress proxy (pair it with `HTTPS_PROXY`/`NO_PROXY` in the container's env file). One network name, not `host` or `none`; read from the launching shell only. | the host launcher | unset (docker's default bridge) |
| `WOLTSPACE_DOCKER_MEMORY` | The container's memory cap, passed as `docker run --memory`: a whole number with an `m` or `g` unit, e.g. `4g` or `512m` (a bare number, `0g` or anything else stops `start` before the old container is removed). At the limit the kernel kills one process inside the container, often the largest, which may be the lodge server or an agent; the container has no `--restart`, so it can stay up with a dead server. On macOS the Docker Desktop or Lima VM's own size is the real limit, and a larger `--memory` is accepted silently; the VM's page cache can stay high until the container or the VM is restarted. Read from the launching shell only. | the host launcher | unset (no cap) |
| `WOLTSPACE_ENV_FILE` | The env file the launcher seeds. Only a path outside the data root is passed to `docker run --env-file`, out of the container's reach (the container's first process runs as root with that environment); a custom file inside the data root is refused. The data root's own `.env` never goes to docker: the container entrypoint loads it after dropping root, so nothing in it reaches the first process or the root phase. The process environment wins over the data root's `.env`, so it needs no copy there. `init` seeds it from `.env.example` only when it is missing, and turns its commented `# WOLTSPACE_PUBLIC_TUNNEL=false` line, if there is one, into the public-link answer (`false` when non-interactive), in a file you made too. A file made before the lodge does not make `init` treat an empty data root as an existing lodge. Read from the launching shell only. | the host launcher | `<data root>/.env` |
| `WOLTSPACE_LOCAL` | Sticky equivalent of `--local`: build the image from this checkout. | the host launcher | `false` |
| `WOLTSPACE_NONINTERACTIVE` | Run `init` without prompting. Pair with `WOLTSPACE_INIT_WOLT_NAME` to name the first wolt. | the host launcher | unset |
| `WOLTSPACE_INIT_WOLT_NAME` | Which wolt a fresh non-interactive `init` should **create**. A different question from `WOLTSPACE_WOLT_NAME`, which names the wolt a shell already belongs to — see the note below. | the host launcher | unset (the lodge asks) |
| `WOLTSPACE_PYTHON_VERSION` | Build arg: the CPython version uv installs, root-owned, into `/opt/woltspace/python` for woltspace itself. The image then has two Pythons: that one and Debian's `python3` (3.11), kept for scripts that call it directly. A session's own uv still installs other versions into its home. Not passed through by the launcher. | `container/Dockerfile` | `3.13` |
| `WOLTSPACE_BRANCH` | Build arg naming the branch the image installs from. | `container/Dockerfile` | `main` |
| `WOLTSPACE_PYPI_VERSION` | Build arg: the `woltspace` version the image installs. | `container/Dockerfile` | the release being built |
| `WOLTSPACE_TUI_VERSION` | Build arg: the `@woltspace/tui` version the image installs. The tui declares the minimum `woltspace` version it needs; woltspace does not check the tui's version, so the two are installed and upgraded on their own. | `container/Dockerfile` | the release being built |
| `WOLTSPACE_NODE_SUDO` | Build arg: `false` builds an image where `node` cannot become root (no sudoers rule, no `sudo`). A session can then no longer `apt-get install`, nor install into the root-owned global npm/uv dirs; bake such tools into the image. The launcher reads it from the launching shell, else from a `WOLTSPACE_ENV_FILE` outside the data root; never from the data root's `.env`, which the container can write. Unset, a fresh `init` or a build with no local image builds `false`; any other build keeps the current image's label (no label: `true`). The label lives on `WOLTSPACE_IMAGE` (default `woltspace`): a second lodge on the same machine must set its own `WOLTSPACE_IMAGE`, or its fresh `init` rebuilds the shared image without sudo and the first lodge loses sudo at its next start. The image records the value as the label `woltspace.node_sudo`; when it says `false`, the launcher runs the container with `--security-opt no-new-privileges`, so no setuid binary can raise a process's privileges either. | `container/Dockerfile`, the host launcher | `false` on a fresh `init` or with no image, else the image's label, else `true` |
| `WOLTSPACE_ENGINES` | Build arg: which engines the image carries, `all` or a comma-separated list of `codex`, `opencode`, `pi`, `hermes`, `antigravity` (Claude Code is always in; `claude` on its own is the smallest image). No spaces or empty entries. Fewer engines make a smaller image: Claude Code alone takes about 2 GB less than all six. Read from the launching shell; when unset, a rebuild keeps the current image's choice, and an image without one gets `all`. A fresh `init` starts over with `all`. The choice lives on `WOLTSPACE_IMAGE` (default `woltspace`): a second lodge on the same machine must set its own `WOLTSPACE_IMAGE`, or its `init` replaces the first lodge's image and its engines. The image records the choice in `/etc/woltspace/engines`, which is what the lodge reads; setting the variable on a running container changes nothing. A wolt set to an engine the image lacks is refused with a message until you rebuild with it. | the host launcher, `container/Dockerfile` | `all` |
| `WOLTSPACE_CLAUDE_MANAGED_SETTINGS` | Build arg: a path inside the build context (the checkout for `--local`, `container/` otherwise) installed as `/etc/claude-code/managed-settings.json`, root-owned 0644: the Claude Code settings no user or project file can override. Must be valid JSON. Passed through from the launching shell on every build. | `container/Dockerfile`, the host launcher | unset (none) |
| `HOST_UID` / `HOST_GID` | The host user the container's `node` user is matched to, so files a wolt writes are readable on the host. | `container_entrypoint.run_root_phase` | the invoking user |

The launcher also rotates the container's log on every `start`: `--log-opt max-size=20m --log-opt max-file=3`
when the daemon's logging driver is `json-file` or `local` (or unreported), `--log-opt max-size=20m` for podman's
`k8s-file`, and nothing for any other driver (`journald`, `syslog`, ...), which manages its own log and would refuse
these options. The options apply from the next `start`, which recreates the container and drops the old log.

### A second, hardened lodge

The launcher's options only add up to a locked-down lodge when they are set
together. They are read from the launching shell only, so keep them in a small
script you run for that lodge, never in its data root's `.env`:

```bash
export WOLTSPACE_WOLTS_DIR=~/lodge-b
export WOLTSPACE_CONTAINER=lodge-b
export WOLTSPACE_IMAGE=lodge-b
export WOLTSPACE_PORT=7778
export WOLTSPACE_NODE_SUDO=false
export WOLTSPACE_CLAUDE_MANAGED_SETTINGS=managed-settings.json
export WOLTSPACE_ENV_FILE=~/lodge-b.env
export WOLTSPACE_PUBLISH_HOST=127.0.0.1
export WOLTSPACE_DOCKER_NETWORK=lodge-b-egress
woltspace init
```

- `WOLTSPACE_WOLTS_DIR`: its own data root, so the two lodges share no wolts or state.
- `WOLTSPACE_CONTAINER`: its own container, so `start` and `stop` never touch the other lodge's.
- `WOLTSPACE_IMAGE`: its own image, so a build for either lodge never retags the other's.
- `WOLTSPACE_PORT`: its own host port, since the other lodge holds 7777.
- `WOLTSPACE_NODE_SUDO=false`: `node` cannot become root, and the launcher adds `no-new-privileges`.
- `WOLTSPACE_CLAUDE_MANAGED_SETTINGS`: Claude Code settings no session can override (a JSON file in the build context).
- `WOLTSPACE_ENV_FILE`: outside the data root, so a session cannot write variables the root phase receives at the next create.
- `WOLTSPACE_PUBLISH_HOST=127.0.0.1`: the port is reachable from this machine only (this is the default, kept explicit here).
- `WOLTSPACE_DOCKER_NETWORK`: a network you made whose only way out is your egress proxy (`HTTPS_PROXY` in the env file).

### Creating a wolt vs. being one

`WOLTSPACE_INIT_WOLT_NAME` and `WOLTSPACE_WOLT_NAME` look like the same
question and are not. The first says *create a wolt with this name*; the second
says *this process belongs to that wolt*, and it reaches every session, cron and
worktree shell. A scripted install launched from inside a wolt would otherwise
read the ambient value and silently name the new wolt after the current one.

So the launcher resolves the first wolt's name in this order:

1. `WOLTSPACE_INIT_WOLT_NAME`, if set.
2. otherwise `WOLTSPACE_WOLT_NAME` — deprecated for this purpose, honoured for
   install scripts that predate the split, and reported on stderr.
3. except when `WOLTSPACE_WOLT_SESSION` is also set, which means the value
   arrived ambiently from a wolt session. Then it is ignored and the reason is
   printed, and the lodge asks for a name the usual way.

The deprecated step 2 goes away at 1.0 with the rest of the legacy names.

## Tests

| name | purpose | consumed where | default |
|---|---|---|---|
| `WOLTSPACE_TEST_LIVE_SEND` | Opt in to tests that talk to the live bot and reach a real phone. | `test/conftest.py` | off |
| `WOLTSPACE_TEST_REAL_SPAWN` | Opt in to tests that boot a real agent process. | `test/conftest.py` | off |
| `TEST_CHAT_ID` | The dedicated test group chat. Never discovered, only configured. | `test/conftest.py` | unset |
| `TEST_VERBOSE` | Post per-test results to the test group. | `test/run-tests.sh` | on |

---

## Time zone

The lodge runs on the container's local time, and so does everything that
reads the clock: the wolf fires `0 9 * * *` at 09:00 on that clock, and
`woltspace wolf list` shows that zone in its header and every next run in it.
The image sets no zone, so a container lodge runs on UTC by default. A native
lodge uses its machine's own zone.

To run on a named zone instead, put the standard `TZ` variable with an IANA
name in the data root's `.env` (or an external `WOLTSPACE_ENV_FILE`); the image ships the zone database:

```bash
# any IANA name, e.g. Asia/Tokyo
TZ=Europe/Berlin
```

A named zone follows its daylight-saving changes, so a cron keeps its local
hour across them without edits; DST gaps and repeated hours still need review.
UTC never shifts, which suits schedules tied to a global time. A fixed offset
such as `Etc/GMT-2` never changes for DST either.

The env file is read only when the container is created. Recreate it with
`woltspace stop` then `woltspace start` (or `woltspace rebuild`); `start` on a
stopped container restarts it with its old environment, and setting `TZ` in
a shell changes nothing for the running lodge. Then check the zone and the
next runs:

```bash
woltspace wolf list    # header: "lodge time · Europe/Berlin"
```

**Moving an existing lodge.** Nothing rewrites schedules for you; review them
together before you recreate the container:

- **Recurring crons** keep their hours on the new clock. An hour that was
  converted from local time to UTC by hand goes back to the local hour.
- **One-offs** (`at`) without an offset are wall-clock times, read in the new
  zone: each moves by the zone difference, and one already past fires as soon
  as the wolf starts. An `at` with an explicit offset keeps its moment.
- **Manual DST reminders** (crons that tell you to shift the others twice a
  year) are no longer needed once the zone is named; remove them.
- **Catch-up.** Last-run stamps are wall-clock minutes without a zone, and
  they are kept. On the first start in the new zone, a cron that already ran
  that day can match its last 24 hours again and fire once more. Set
  `"catch_up": false` on the crons where a repeat matters, and put it back after
  the first day if you want catch-up.

Per-cron zones do not exist; one zone serves the whole lodge.

## Variables we consume but do not own

These keep the names their own platform gave them, and are configured in
`<data root>/.env`.

**Chat platforms** — `ENABLE_TELEGRAM_BOT`, `TELEGRAM_BOT_TOKEN`,
`TELEGRAM_ALLOWED_USERS`, `TELEGRAM_CHAT_ID`, `ENABLE_SLACK_BOT`,
`SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, `SLACK_OWNER_USER`,
`SLACK_NOTIFY_CHANNEL`, `ENABLE_WHATSAPP_AGENT`, `WHATSAPP_AGENT_TOKEN`. Read by
`src/woltspace/channels.py` when planning connectors, by the Telegram
connector (`container/connectors/telegram/`) and by the Slack adapter in
`container/bot/`. A customized Telegram is a connector folder of its own under
`<data root>/.space/connectors/<name>/` (see `docs/connectors.md`). Slack
always uses the platform's owner-DM Agent View adapter.
`TELEGRAM_ALLOWED_USERS` and `SLACK_NOTIFY_CHANNEL` also name the chats a
wolt may send a file, a voice note or a spoken message to, beside the chat
its session was started from (`server/notify.py`). With no
`SLACK_NOTIFY_CHANNEL`, a file reaches Slack only from a session started in
Slack. Text is not held to these lists.
`BOT_ADAPTER` names which adapter a bot process is.

**Models** — `LLM_MODEL` picks the bot brain's model;
`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY` are passed through
to litellm and the image generator.

**Voice** — `OPENAI_API_KEY` or `GEMINI_API_KEY`, `OPENAI_TTS_MODEL` and
`OPENAI_TTS_VOICE`: see [Voice](voice.md).

**Harnesses** — `CLAUDE_CONFIG_DIR`, `CLAUDE_CODE_OAUTH_TOKEN`,
`CLAUDE_CODE_DISABLE_AUTO_MEMORY`, `CODEX_HOME`, `OPENCODE_CONFIG_DIR` and the
`XDG_*` directories. Located by `container/lib/harness_auth.py`, carried into
sessions by `_SESSION_ENV_KEYS` in `container/lib/session_runtime.py`, and set
per wolt by the `container/bin/w*` wrappers. Signing in to a
container lodge: [stay signed in](containers.md#stay-signed-in).

**Cloudflare** — `CLOUDFLARE_TUNNEL_TOKEN` and `CLOUDFLARE_TUNNEL_URL` run a
named, Access-gated tunnel; `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` and
`CLOUDFLARE_ZONE_ID` are used by the `cloudflare` skill to manage it. Consumed
in `server/tunnel.py` and `container/lib/tunnel.py`.

**GitHub** — `GITHUB_APP_ID`, `GITHUB_APP_INSTALLATION_ID`,
`GITHUB_APP_PRIVATE_KEY`, minted into a short-lived token by
`container/bin/gh-app-token`.

**Spotify** — `SPOTIFY_ID`, `SPOTIFY_SECRET`, `SPOTIFY_USER`,
`SPOTIFY_REFRESH_TOKEN`, `SPOTIFY_ACCESS_TOKEN`, for the digest's playlist
curation in `container/cron/digest.mjs`.

**Ambient** — `HOME`, `PATH`, `PORT`, `TUI_PORT`, `HUMAN_NAME`, `DEV_MODE`,
`LANG`.
