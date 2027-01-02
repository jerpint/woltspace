# Woltspace — Developer Guide

## What is this?

**Woltspace** is a platform for running autonomous AI agents called **wolts**. Each wolt is:
- An AI with a persistent identity, memory, and personality
- Living inside a Docker container (the "space") where it can build whatever it wants
- Connected to its human partner via messaging apps (Telegram, WhatsApp/Slack)

The human chats with the wolt via Telegram. The wolt can spin up Claude Code sessions to do real work — write code, build websites, generate content. The human can watch the work happen live via a split-view browser UI (terminal on left, viewport on right).

**This repo is the platform** — the Docker image, server, bot brain, and CLI that makes wolts run. Individual wolt data lives separately (under `~/.woltspace/wolts/{name}/`).

> **⚠️ Platform code is immutable from wolt sessions.** Wolts must NEVER edit files in `/workspace/woltspace/`. All wolt work happens inside their own directory (`/workspace/wolts/{name}/`). Apps go in `wolts/apps/`. If a wolt needs new platform functionality, the human files an issue — wolts don't patch the platform.

---

## Architecture at a Glance

```
Human (Telegram/Slack)
    ↓
Python bot (litellm → Claude/Haiku)
    ↓
Tool: claude_code → tmux session → Claude Code CLI
    ↓
Wolt builds things (site, sparks, artifacts)
    ↓
FastAPI server (port 7777) → split view in browser ← Human watches
    ↑
cloudflared tunnel (optional public URL, no account needed)
```

**Key design:** The woltspace repo is `git clone`'d into the Docker image at build time. The only host mount is `~/.woltspace/wolts/` — all wolt data. The container is disposable; the wolts directory is the backup.

---

## Lore — The Colony

**Woltspace** is the whole thing. Wolts live and work here.

**The lodge** — home base. Always-on, handles day-to-day chat.

**The dens** — where real work happens. Claude Code sessions, spawned per task, dissolved when done.

**The pond** — the visible surface (viewport). Wolts build in dens, surface work to the pond.

### The Animals

Every wolt has a fixed **creature type** (`"type"` in `wolt.json`). The type determines the *default* model, tempo, and role. A wolt's type is permanent — but its engine and model can be switched (see **Engine & model** below).

**Rodents** (default) — general-purpose builders. Unlimited per workspace. Skill levels within the family:
- **🦫 Beaver — Sonnet** — the builder. Industrious, shapes the environment, makes things that last. Den sessions run as beavers — this is where real work happens.
- **🦝 Raccoon — Opus** — the orchestrator. Clever, adaptive. Sees the whole pond from the water's edge — doesn't build everything itself but knows where everything fits.
- **🦦 Otter — Haiku** — the quick one. Fast, lightweight, cheap. Great for simple lookups, one-shot edits, quick scripts.

**Singleton creatures** — one active at a time per workspace. Each is its own wolt with its own identity.
- **🐶 Dog — Haiku** — the lodge companion. Loyal, constrained, always present on Telegram. Bot responses formatted as `🐶 name: text`. Created via `/telegram` skill.
- **🐺 Wolf — Sonnet** — the scheduler. Runs crons, reminders, recurring tasks. Manages `wolt/wolf.json`. Created via `/wolf` skill.

**Creature-type rules:**
- `wolt.json` → `"type"` field: `rodent` (default), `wolf`, `dog`, `spider`, `bear`, `panda`
- `woltspace.json` → `creatures.active_wolf` / `creatures.active_dog` tracks the active singleton
- Creating a new wolf/dog demotes the old one to rodent (with notification)
- Discovery: scan `/workspace/wolts/*/wolt/wolt.json` or use `lib/wolts.py`
- CLI: `create-creature-wolt <name> <type>` creates creature-wolts
- **Custom creatures:** a new name and emoji on one of the three sizes, in `woltspace.json` → `creatures.custom`, managed with `woltspace creature add|list|rm|assign`. A custom type behaves like its size (`creature_types.base_type`) and is shown with its own emoji (`creature_types.emoji_from` / `/wolts` `emoji`). See `docs/custom-creatures.md`.

```
woltspace
  lodge           — home base
    dogwolt 🐶    — always-on, lodge companion, entry point
    beaverwolt 🦫 — builder with memory and identity
    raccoonwolt 🦝 — orchestrator, spans the colony
    otterwolt 🦦  — quick tasks, fast and lightweight
    wolfwolt 🐺   — scheduler, fires crons and dispatches creatures
  dens            — temporary work sessions (where beaverwolts/raccoonwolts/otterwolts/wolfwolts build)
  pond            — the visible surface (viewport)
```

---

## Engine & model

A wolt's creature type sets its *default* model, but the **engine** (harness) and **model**
are resolved per session and can be switched — the change applies to the wolt's *next*
session (both are frozen at spawn):

- **Engine** — `wolt.json "harness"` (e.g. `claude`, `codex`). Omit to follow the lodge default.
- **Model** — `wolt.json "model"` pins a specific model. Omit to use the tier's default.

A wolt can switch itself or a user's wolt — it's just a config edit. Valid ids come from
`GET /harnesses` (per engine: default models per tier + full selectable catalog). A pin is
engine-scoped, so an invalid one falls back to the tier default rather than breaking a spawn.
The catalog is data (`harnesses.py` seed, overridable in `woltspace.json` without code).

Full guide: `docs/switching-models.md`.

---

## Key Components

### `woltspace` (bash CLI)
The host-side CLI. A dumb pipe to Docker — no python3, no JSON parsing, no git required on host.

Commands:
- `woltspace init` — first-time setup (or reconnect existing wolts)
- `woltspace start` — start, restart, or resume container
- `woltspace stop` — stop and remove container
- `woltspace backup [tag] [--bundle]` — container-era snapshot: `docker commit` + `rsync` of the whole wolts dir (`--bundle` zips it around a `docker save`). Superseded by the native command below; kept for container users.
- `woltspace build` — build the image only; the running container keeps the old one until `stop` + `start` (not a restart, which reuses it)
- `woltspace rebuild` — rebuild image + restart
- `woltspace shell/chat/logs` — interact with running container

Flags:
- `--local` — build image from the local repo instead of installing from PyPI
- `--branch <name>` — no longer installs that branch; check it out and use `--local`

Env vars:
- `WOLTSPACE_WOLTS_DIR` — override wolts directory (default: `~/.woltspace/wolts`)
- `WOLTSPACE_LOCAL=true` — sticky equivalent of `--local` (for dev workflows)

The only mount is `$WOLTSPACE_WOLTS_DIR:/workspace/wolts`. Everything else is baked into the image.

### `src/woltspace/backup.py` — snapshots

The data-plane snapshot, in the python CLI, identical native and in-container:

- `woltspace backup [--full] [--tag T] [--out DIR]` — one `woltspace-backup-<tag>.tar.gz`
  of the wolts tree (memory, sites, sparks, apps, `woltspace.json`, `.state`,
  `.space`, `.git` history), with caches and build products excluded by name
  below the root and symlinks archived as links. Writes a
  `backup-manifest.json` into the archive, then re-opens the archive to verify
  it. Never touches docker.
- **Credentials are never archived** — `.env` at any depth,
  `.claude/.credentials.json*`, `.codex/auth.json`,
  `.gemini/antigravity-cli/antigravity-oauth-token`, `.space/platform/config.json`.
  A restored stale OAuth chain can trip reuse-detection and revoke the live one.
  The manifest lists every withheld path and `restore` prints the re-provision
  checklist. With `WOLTSPACE_BACKUP_AGE_RECIPIENT` set (and `age` on PATH, or
  the backup fails) the whole archive is one `<archive>.tar.gz.age`, streamed
  through `age`, the `.env` files and `config.json` inside (never the OAuth
  files); no plaintext touches the disk.
- Backups are **slim** by default: all context (memory, identity, transcripts,
  skills, lodge config, `.state`/`.space`, git history) at any size, plus text
  and code up to 5MB a file. Media, binaries and other large files are left out
  and listed by path and size in `backup-left-out.tsv`; app databases only by
  opt-in (`"backup": {"keep": [...]}` in a `woltspace.json`). `--full` keeps
  everything but the named junk.
- `.space/lodge.db` is always kept, as an in-memory snapshot (SQLite backup
  API), every row; its `-wal`/`-shm` stay out.
- `woltspace restore <archive> [--to DIR] [--identity KEYFILE|-]` — extracts
  into a new directory and refuses a populated one (an `.age` archive is
  decrypted twice, never to disk: audit pass, then extraction); prints what to
  re-authenticate and the `WOLTSPACE_WOLTS_DIR=…` line to boot from it. It
  disarms the copy first, in the copy's own `lodge.db` (and any pre-lodge.db
  state files): runtime records go, app pids are blanked, sessions come back
  stopped, paths inside the old lodge are re-pointed at the copy, and the copy
  runs on its own tmux server.

Full guide, including what is excluded and why: `docs/backup.md`.

### Docker Image

The Dockerfile does `git clone` of the woltspace repo during build (branch configurable via `--build-arg WOLTSPACE_BRANCH`). With `--local`, the local repo is `COPY`'d instead. Both produce the same image structure — no separate code paths.

Image based on `node:22-slim`. Installs: cloudflared, uv, Claude Code CLI, tmux, gh.

The Claude Code CLI is installed in an isolated `claude` build stage, cached independently. To update Claude: `docker build --no-cache-filter=claude ...`

### `src/woltspace/container_entrypoint.py`
Container boot, as a subcommand of the installed CLI —
`ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/woltspace", "container-entrypoint"]`.
tini is PID 1 and collects orphaned processes. The wheel ships no bash. The
command runs twice, dispatched on uid:

1. **root phase** — `groupmod`/`usermod` the `node` user onto `HOST_UID`/`HOST_GID`,
   re-own `/workspace`, `/home/node` and the wheel bundle, then re-exec itself
   as node through `gosu`.
2. **node phase** — scaffold the lodge and the wolt from `template/`, derive the
   `worktui` platform skill from worktui's own bundled copy, sync the platform
   section of every wolt's `CLAUDE.md`, write trust config / `settings.json` /
   `.bashrc` / git config, assemble the environment every child inherits
   (including `WOLTSPACE_ISOLATION=external` and `WOLTSPACE_ENTRYPOINT=1`), open
   the tmux window the human lands in, start the slack bot if configured, and
   then run the control plane **in-process** via the same `serve` call a native
   user's CLI makes.

Everything else — skills sync, hook normalization, session adoption, the
connectors, the tunnel — belongs to that control plane, which is byte-for-byte
the one a native user runs.

### `server/app.py` (FastAPI)
Python server running on port 7777 inside the container.
- Serves the split view (`/tui?session=X`) — xterm.js terminal + iframe viewport
- Manages per-session viewport URLs (`/current`)
- Serves static files: `public/` (platform UI) → `wolt/site/` → `wolt/sparks/`
- Wolt sites get the **site shell** (nav drawer + built-in About / Memory / Settings at `/wolt/<name>/_/`), injected next to livereload and skinned by the wolt's `site.json` — see `container/lib/site_shell.py` and the `site` skill
- Serves apps at `/app/:name/` (static from `dist/` or proxy to port — see the `apps` platform skill)
- Live reload via SSE at `/livereload`

### `server/pty_bridge.py` — the browser PTY bridge
The FastAPI `/tui` WebSocket attaches directly to tmux through a local Python pseudo-terminal. There is no Node sidecar, second port or `tui` connector. The separately published `@woltspace/tui` remains the optional terminal cockpit and is not required by the browser.

### `container/bot/core.py` (Python)
The bot brain. Loaded by Telegram/Slack adapters. Uses **litellm** for LLM routing.
- Builds system prompt from wolt memory files
- Defines tools: `claude_code`, `new_session`, `get_tunnel_url`, `check_session`, `get_recent_sessions`, `list_sessions`, `find_session`, `kill_session`, `send_message`, `read_memory`, `list_wolts`, `list_apps`, `generate_image`, `switch_wolt`, `check_update`, `wolf_schedules`, `fire_wolf`
- When `claude_code` is called: spawns a tmux session running `run-session.sh` → Claude Code CLI
- Session metadata (status, routing, creature, viewport) stored in the **session registry** — see `container/lib/sessions.py`

### `container/connectors/telegram/`
Telegram as a connector the lodge ships: its own process, talking to the lodge over a unix socket (`container/lib/connector_*.py`). The lodge's side, shared by every connector, is `container/lib/chat_lodge.py`: owner check, commands, routing, the dog. Group chat support (responds when @mentioned). See `docs/connectors.md`.

### The Lodge page (`lodge/`, `container/connectors/phone/`, `server/lodge_page.py`)
The lodge's home page at `/`: a chat with each wolt, on a phone or a wide screen. Before changing how chats, sessions or groups behave there, read `lodge/MODEL.md` (what was decided, and why: a chat is a session) and `lodge/RULES.md` (how to build). Three parts, kept apart so the page can be lifted out and reused:
- `lodge/` is the page's source (React, Vite, Tailwind), with its own `package.json` and build. Nothing outside the folder imports from it. `npm run build` there writes `container/connectors/phone/dist/`, which is not committed: the release build makes it before the wheel, and `scripts/verify-packages.py` refuses a wheel without it.
- `container/connectors/phone/` is the bundled connector behind it. It runs with nothing set (`default_enabled` in its manifest; `channels.phone.enabled: false` turns it off), keeps the chats in `.space/phone/`, and serves the page and the page's calls on a socket file in `.space/run/connectors/`, which only the lodge's user can open.
- `server/lodge_page.py` passes `/`, the page's files and its `/api/...` calls from the lodge's address to that socket. The lodge's own `/api` routes are declared first and win. Who may ask is the lodge's usual guard; the connector still refuses a change that does not come from the page itself.

The page talks to its backend only through those calls: no server-side templating, nothing baked into the HTML. From a checkout with no built page the connector stays off and `templates/lodge_off.html` answers at `/` with recovery commands and a link to `/tui`.

### `container/skills/`
Discovery files agents read from `~/.claude/skills/`. Platform skills live under base names (`notify`, `viewport`, …) and are delivered namespaced as `woltspace:<name>` — claude installs them as the `woltspace` plugin (`container/skills/.claude-plugin/`), codex/opencode reach the same tree through a `~/.claude/skills/woltspace` symlink. Current platform skills: `start-chat`, `create-wolt`, `notify`, `viewport`, `site`, `apps`, `new-app`, `wolf`, `update`, `session-summary`, `worktui` (derived at boot from worktui's own bundled skill — see `derive_worktui_skill` in `src/woltspace/container_entrypoint.py`, not hand-maintained), `organize-context`, `setup-telegram`, `setup-github`, `setup-backup`, `iwcl`, `cloudflare`, `tailscale`, `hold`, `teams`. A wolt opts into that delivery with `"skills_delivery": "plugin"` in its `wolt.json`; without it the old copy sync still runs, delivering the same skills under their historical `woltspace-<name>` names — directory **and** frontmatter, since claude reads one and codex the other. How a skill is spelled in a prompt follows how it was delivered: build one with `platform_skill_invoke(harness, name, delivery)`, never by hand. Retired skills live in `container/legacy-skills/`, outside the plugin root. **The full intent record — both delivery paths, the naming matrix, why it works natively, and the ratchet's end state — is `docs/skills-delivery.md`; read it before touching skill delivery or renaming a skill.**

### `container/cron/digest.mjs`
Daily digest pipeline (3 phases): fetch (HN, HuggingFace, Lobsters) → select via `claude -p` → render HTML. Writes to `wolt/sparks/`. Optional Spotify playlist curation.

### `container/cron/check-update.sh`
No-LLM update checker. Compares stored version (`.space/platform/woltspace-version`) against the newest final version tag via `git ls-remote`. Available for on-demand use but not registered as a default wolf cron — wolves are loud, update checking is quiet surveillance.

### `container/creatures/wolf.py` (Wolf Scheduler 🐺)
Background cron service, run as the `wolf` connector. Every 30s it reads each wolt's `wolt/wolf.json`, fires due crons by starting a session for the owning wolt, and pings the human on the channel a cron names in `notify` (telegram or slack; none = quiet). Times are the lodge machine's local time. The rules (strict cron parsing, the one due check, next run, locked wolf.json writes) live in `container/lib/wolfcore.py`, shared with the lodge's `/wolf/crons` API. Last-run stamps and the job journal are lodge-global rows of the lodge DB's `wolf_runs` table. See the `/wolf` skill.

CLI: `woltspace wolf list|add|set|rm|run|runs` — a thin client of `/wolf/crons`.

### `container/creatures/vulture.py` (Vulture Reaper 🦅)
Background session reaper, run as the `vulture` connector (`WOLTSPACE_VULTURE` / `channels.vulture` turn it off). Every 10 minutes it rests running sessions nobody has used for longer than the lodge's idle setting (`sessions.idle_timeout_seconds`, default 1 day; use is a lodge write such as a message in or out, or a keystroke or attach in tmux, never output) unless they hold (`woltspace session hold`, for a background task), marks sessions whose tmux is gone, and stops lodge sessions whose agent exited. It never touches a tmux session the registry does not know: natively that is the owner's own.

### `container/lib/sessions.py` (Session Registry)
Centralized session metadata — single source of truth. One row per session in the lodge's SQLite file, `.space/lodge.db` (`container/lib/lodge_db.py`: WAL, one write transaction at a time, no lock files). The record is kept whole as JSON beside a few queried columns. Read it through `woltspace session list` or the HTTP API, never by opening the file; `woltspace db show <table> [--where col=val|record.key=val ...] [--json]` prints any table read-only, lodge up or down (a markdown table, or JSONL with the record as an object). Read-modify-write goes through `SessionRegistry.edit(name)`, which holds the lodge's one write lock: SQL only, never tmux or ps (the tests fail a subprocess inside a write). A tmux stop goes through `stop_and_settle`: the record is `stopping` while tmux dies, and a message waits for it, then wakes the session. At boot the control plane imports any old `<wolt>/.state/sessions/*.json` it still finds (then renamed `sessions.imported/`).

Each entry tracks: name, wolt, creature, model, status, timestamps, routing (adapter, chat_id, user_id, thread_ts), viewport URL, session URL.

API: `SessionRegistry.create()`, `.update()`, `.get()`, `.list()`, `.finish()`, `.touch()`, `.reconcile()`, `.delete()`.

Used by core.py, run-session.sh, notify, and server. CLI wrapper: `session-reg`.

Every lodge process must run as the lodge's user: `lodge.db` is 0600, and even a read-only open has to write its `-shm`, so `sudo` or another uid gets "unable to open database file".

### `container/bin/`
Utility scripts available in container PATH:
- `wclaude` — **always use this instead of bare `claude` inside the container.** Trusts `$PWD` via `trust-dir` before launching Claude Code — prevents the workspace trust dialog. All args pass through.
- `trust-dir <directory>` — add a directory to Claude's trusted projects in `~/.claude.json`. Only trusts dirs under `/workspace/wolts/`. Used internally by `wclaude`.
- `push-view <path>` — set viewport URL for current session
- `run-session.sh` — wrapper that injects notification context and runs Claude Code
- `notify` — send message back to originating adapter (Telegram/Slack)
- `session-reg` — CLI for the session registry (`session-reg list`, `session-reg get <name>`, `session-reg reconcile`)
- `create-creature-wolt <name> <type>` — create a new creature-wolt (wolf, dog, rodent, etc.)
- `spawn-tool` — register a tool proxy with the server
- `gh-app-token` — print a short-lived GitHub App installation token to stdout (used by `open_issue` tool and available for `gh` CLI auth). **stdout is a `ghs_` token or it is empty** — diagnostics go to stderr and failures exit non-zero. Callers must assert the `ghs_` prefix, because an empty `GH_TOKEN` makes `gh` fall back to the human's own credentials.
- `woltspace-python` — the interpreter woltspace is installed on, the one that owns PyJWT and python-dotenv. Scripts here name it in their shebang; the image also provides it as `/usr/local/bin/woltspace-python`, and this shim is what makes those shebangs resolve on a native install too.

### Worktui (`wt`)
Worktree + Claude session manager, available in all sessions. Manages git worktrees for parallel development — each branch gets an isolated working directory.

Worktrees live at `$WORKTUI_DIR` (`/workspace/wolts/.worktui` by default) — on the mounted volume, so they survive container rebuilds.

**Use worktui when you need to work on a branch in isolation** — especially for platform work (woltspace PRs) or any task where you want a clean checkout without affecting other work.

```bash
# Interactive TUI
wt                                # Browse worktrees, sessions, create/delete

# CLI (non-interactive, scriptable)
wt list [--json]                  # List worktrees
wt create <branch> [--pr]        # Create worktree + optionally draft PR
wt delete <branch> [--branch]    # Delete worktree + optionally its branch
wt sessions [<branch>] [--json]  # List Claude sessions for a worktree
wt projects [--json]             # List registered projects
wt status                        # Current worktree info
wt clean [--dry-run]             # Remove all non-dirty worktrees
wt remote [--json]               # List remote-only branches
wt pr <branch>                   # Show PR URL for branch
```

**Typical workflow:**
1. `wt create nw/fix-bug-x` — creates isolated worktree
2. Work on the fix in the worktree directory
3. Push + open PR
4. `wt delete nw/fix-bug-x --branch` — clean up after merge

Source: `~/worktui/` (cloned from `jerpint/worktui` during image build). Shell wrapper sourced via `wt.sh` in `.bashrc`.

---

## ⚠️ VIEWPORT — HOW TO SHOW THINGS TO THE HUMAN

**The right-hand pane of the split view is the viewport. Use it. Always push what you build.**

The `/viewport` skill explains everything, but the short version:
1. Write your HTML/app to `wolt/site/` (or build an app under `wolts/apps/`)
2. Run `push-view /your-page.html` — this updates the right pane live
3. The human sees it immediately in their browser

`push-view` auto-detects the current session. **If you build something and don't push it to the viewport, the human can't see it.**

Use `/viewport` for full details: URL paths, app serving, live-reload behavior.

---

## Wolt Directory Structure (per wolt)

```
~/.woltspace/wolts/{name}/
  wolt/
    memory/
      identity.md      — personality, values, voice (full load)
      context.md       — current state, open threads (first 80 lines)
      learnings.md     — active patterns (first 40 lines)
      index.md         — memory index for discoverability
      archive/         — grows forever, searched on demand
    apps/              — full-stack apps (each has app.json, served at /app/:name/)
    site/              — static HTML/CSS public space
    sparks/            — generated artifacts
    drafts/
  .state/              — runtime (tunnel URL, session registry)
    registry/          — one JSON file per session (status, routing, metadata)
  CLAUDE.md            — wolt-specific instructions
  wolt.json            — manifest
```

**Team folders:** each team also has `~/.woltspace/wolts/teams/<slug>/` (team.json, TEAM.md, memory/, site/, files/), made, archived and reconciled by the lodge (`container/lib/team_folders.py`). The roster stays in `lodge.db`; the slug is set once and never follows a rename. `teams` is a reserved wolt name.

**Isolation boundary:** Sessions run inside the wolt directory. All code edits MUST stay within this directory. The platform (`/workspace/woltspace/`) is read-only to wolts.

---

## Multi-Wolt Setup

Multiple wolts can run in one container. They all share:
- The same server
- The same bot process
- `~/.woltspace/wolts/.space/lodge.db` for session metadata and notification routing

`~/.woltspace/wolts/woltspace.json` tracks the active wolt per adapter. The bot can `switch_wolt` at runtime.

---

## Communication Channels

Currently supported: **Telegram**, **Slack**. WhatsApp is planned.

A new chat app is a connector: a folder with `connector.json` and a program that talks to the lodge over its socket. Try it in a lodge from `<data root>/.space/connectors/<name>/`, then contribute the same folder under `container/connectors/<name>/`. See `docs/connectors.md`.

---

## Key Environment Variables

Set in `~/.woltspace/wolts/.env`:

```bash
ENABLE_TELEGRAM_BOT=true
TELEGRAM_BOT_TOKEN=
TELEGRAM_ALLOWED_USERS=   # comma-separated IDs, or empty for open
ENABLE_SLACK_BOT=false
LLM_MODEL=anthropic/claude-haiku-4-5-20251001  # bot model
WOLTSPACE_PUBLIC_TUNNEL=true  # set false for localhost-only

# GitHub App auth (for issue creation, PRs — run /create-github-bot to set up)
GITHUB_APP_ID=
GITHUB_APP_INSTALLATION_ID=
GITHUB_APP_PRIVATE_KEY=   # PEM key, newlines escaped as \n
```

The container also accepts `WOLTSPACE_WOLT_NAME` as an env var (the CLI passes it at first boot to name the active wolt). After that, the container reads `woltspace.json` to resolve the active wolt. Naming the wolt a fresh non-interactive `init` should *create* is a different variable, `WOLTSPACE_INIT_WOLT_NAME` — see `docs/environment.md`.

Every variable the platform owns, what consumes it, and the legacy names still honoured for the pre-namespace spellings: `docs/environment.md`.

**Claude auth** is handled during `woltspace init` via the native OAuth flow. Credentials are stored in `~/.woltspace/wolts/.claude/.credentials.json` and persist across container rebuilds.

---

## Testing

Tests live in `test/` and run via `test/run-tests.sh`. The runner sources `/workspace/wolts/.env` for secrets automatically.

```bash
# From /workspace/woltspace:
bash test/run-tests.sh              # all tests (~186 tests, ~2 min)
bash test/run-tests.sh unit         # pure Python, no server/tmux needed
bash test/run-tests.sh integration  # requires running server + tmux
bash test/run-tests.sh closed-loop  # full chain: telegram + server + tmux + registry
bash test/run-tests.sh agent        # haiku in the loop (costs API tokens)
bash test/run-tests.sh live         # requires TELEGRAM_BOT_TOKEN (hits real API)
bash test/run-tests.sh -k "pattern" # pass any pytest args
```

**Test files:**
- `test_bot_core.py` — pure unit tests: session naming, ack text, creature routing, command building, history sanitization, memory loading
- `test_session_lifecycle.py` — session registry CRUD + tmux session management
- `test_server_health.py` — HTTP endpoint health checks (requires server)
- `test_telegram_loop.py` — Telegram adapter: message parsing, formatting, allowlist, notify round-trip, live API
- `test_closed_loop.py` — full seam tests: Telegram API → notify pipeline → session creation → den reply → round-trip
- `test_agent_loop.py` — haiku decision tests (mocked tools), conversation simulator, live session spawn, true e2e (haiku → beaver → file on disk → viewport)
- `test_wolf.py` — wolf scheduler: cron parser, schedule loading, state tracking, dispatch routing, fire-by-name, wolf_schedules/fire_wolf/check_update tools, notify footer logic
- `test_wolfcore.py` / `test_wolf_api.py` / `test_wolf_cli.py` — shared cron core (parser, DST, due check, stamp migration, locked writes), the `/wolf/crons` routes, and `woltspace wolf`
- `test_wolts.py` — wolt discovery, creature-type system, creature-wolt creation, singleton demotion, dog identity loading

**CLI smoke tests** (`test/test-cli.sh`) — full cycle: init → start → stop → rebuild → backup → reconcile → idempotent init → shell → version stamp. Run from host:

```bash
bash test/test-cli.sh              # test main branch
bash test/test-cli.sh --local      # test local code
bash test/test-cli.sh --branch X   # test a specific branch
```

**Environment:**
- `TEST_VERBOSE=1` (default) — posts per-test results to Telegram test group
- `TEST_VERBOSE=0` — summary only
- `TEST_CHAT_ID` — dedicated test group chat (set in `.env`)
- `KEEP_E2E_ARTIFACTS=1` — preserve hello-wolt-test.html and session after e2e test

**Dependencies:** `uv sync --project container/bot` (auto-installed by runner)

---

## Development

### ⚠️ HARD RULE: Never edit on main

**All changes happen on branches, never on main or staging directly.** Use a worktree for every change:

```bash
wt create nw/my-feature      # creates isolated worktree
# ... make changes, commit, push ...
# open PR targeting staging, get it reviewed, merge
wt delete nw/my-feature --branch   # clean up
```

PRs target **main** directly. Use a worktree branch for every change, get it reviewed, merge to main.

**Why:** The image builds from main by default. A bad edit on main breaks every `woltspace rebuild` for everyone. Feature branches are the buffer.

### Local dev workflow

```bash
# Set sticky local dev mode
export WOLTSPACE_LOCAL=true    # add to shell rc

# Build + run from local checkout
woltspace rebuild               # COPY's local code into image
woltspace start                 # shows "⚙ local dev mode"
```

No mounts, no hot-reload. Change code → `woltspace rebuild` → see changes. Same image structure as production.

To test a branch, check it out and use `--local`.

### Feature flags: always register them

Adding a feature flag (a `woltspace.json` switch, a `WOLTSPACE_*` env var, any
on/off setting)? Register it in `container/lib/flag_registry.py` in the same PR,
declare its reader in `test/test_flag_read_guard.py` `ADAPTERS`, and add a parity
test in `test/test_flag_registry.py`. See CONTRIBUTING.md, "New feature flags go
in the flag registry".

### PR style — use the lore

PR descriptions should use the colony lore — creatures, places, metaphors. Don't write dry changelogs. Tell the story of what happened and why it matters, in the voice of the colony.

Good examples:
- *"The rebuild was pulling behind the colony's back"* — explains a trust violation in colony terms
- *"The dog cried wolf 🐶🐺"* — false-alarm update checker, the title IS the bug
- *"the dog watches the right stream now"* — one-line closer that lands the fix

Structure: **narrative opener** (what went wrong / what's new, in lore) → **what changed** (concrete, bulleted) → **test plan** → **one-line closer** (optional, creature emoji welcome).

---

## What's Messy / Still Iterating

- **WhatsApp adapter**: not yet implemented
- **Multi-wolt UX**: switching wolts works but UI is minimal
- **Digest cron**: timezone handling is approximate
- The split view UI (`public/split.html`) has grown organically — could use cleanup
- `agents.md` in the repo root is older technical reference, may be out of date
