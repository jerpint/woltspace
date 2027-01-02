# Adding a Harness

A **harness** is the CLI coding agent a session runs on — Claude Code and Codex, plus opencode, Pi, Hermes and Antigravity, which are marked `"experimental": True` until real use proves them. Pickers label experimental engines. This guide is for contributors bringing their own. If you can drive an agent from a terminal, keep per-agent state under a directory, and resume a past conversation, it can be a woltspace harness.

## The mental model

Three ideas, kept deliberately separate:

- **Harness = the engine.** The actual CLI binary and how you spell its flags. This is the only thing that varies between agents.
- **Creature / tier = the lore.** `raccoon` (thinker), `beaver` (builder), `otter` (quick) are *relative* capability tiers, not model names. A wolt keeps its creature identity no matter which harness it runs on.
- **Model = `resolve(harness, tier)`.** Each harness maps the tiers to its own model identifiers. `otter` is "this harness's fast model" — `haiku` on Claude, a small model on opencode, and so on.

The load-bearing rule: **sessions are born with a harness and resume on it, for life.** Conversation state doesn't transfer between engines, so a session started on Codex can never be revived by Claude. A wolt can switch its *default* harness for new sessions; old sessions keep theirs. The bridge across a switch is `wolt/memory/` — plain markdown, engine-agnostic by design. Same creature, same memories, different brain stem.

Everything engine-specific lives in one place: `container/lib/harnesses.py`. Adding a harness is adding one entry to the `HARNESSES` table plus a wrapper script. Nothing else in the platform should need to learn how your agent spells its flags — if you find yourself editing `sessions.py`, `run-session.sh`, or the bot to special-case a harness, the abstraction is leaking and the fix belongs in the table.

## The harness entry contract

Each `HARNESSES` entry is a dict. Fields, with what they mean and how `claude` vs `codex` answer them:

| Field | Meaning |
|---|---|
| `wrapper` | Absolute path to the per-wolt wrapper script (see below). Resolved relative to `harnesses.py` so the dev clone drives its own `bin/`. |
| `command` | A builder function `(entry, mode, **kwargs) -> str` that returns the full shell command line. `mode` is `spawn`, `resume`, or `login`. **The only place your CLI's flag syntax exists.** |
| `label` / `emoji` | Display metadata for pickers and badges, exposed through the API. `claude`: "Claude Code" 🟠; `codex`: "Codex" ⬛. |
| `icon` | `/static/engines/<id>.svg`: a one-colour 24×24 line icon, drawn as a CSS mask so it takes the text colour (light, dark, selected). Pickers show it in place of the emoji, which stays as the fallback. Draw a simple glyph of our own rather than a vendor logo. |
| `binary` | The program the wrapper execs (`hermes`, `pi`, …). On a native lodge, creating a wolt or starting a session refuses with "<label> is not installed (no `<binary>` on PATH)" when it is missing, instead of a session that exits 127. Containers are not checked: the engine lives in the image. |
| `process_names` | Set of `comm` names that mean "the agent is live" in a session's process tree. Used by liveness checks and the vulture. Get this wrong and the vulture reaps live sessions. `{"claude"}`, `{"codex"}`. Name the binary as `ps -o comm=` reports it, not the wrapper script: a shebang script is only ever reported as its interpreter (`bash`). The runtime does read argv as well, but only to recognise our own launching shim (`LAUNCHING_NAMES`). |
| `models` | Creature tier → model flag value. Keys: `raccoon`, `beaver`, `otter`, plus legacy aliases `rodent` (→ treat as raccoon) and `wolf` (→ balanced). `claude`: `opus`/`sonnet`/`haiku`. |
| `skill_invoke` | Format string for invoking a **wolt-owned** skill inside a prompt. `claude`: `/{name}`; `codex`: `@{name}`. |
| `platform_skill_invoke` | Format string for invoking a **platform** skill under *plugin* delivery only. Those arrive namespaced (claude installs them as the `woltspace` plugin; codex namespaces any skill tree with `.claude-plugin/` at its root), so they are `/woltspace:{name}` on claude and `@woltspace:{name}` on codex. `opencode` is the exception: it discovers the same tree but namespaces nothing, so its template is the bare ` /{name}` (leading space = palette defuse) and a wolt-owned skill of the same name collides there. Absent = fall back to `skill_invoke`. Under *copy* delivery — the default, and most of the colony — this field is not consulted at all: the skill is a plain copy named `woltspace-{name}`, so `skill_invoke` spells it. `platform_skill_invoke(harness, name, delivery)` in `harnesses.py` is the only correct way to build one. |
| `instructions_file` | The project-instructions filename the agent reads. `claude`: `CLAUDE.md`; `codex`: `AGENTS.md`. The wrapper symlinks it to the wolt's `CLAUDE.md`. |
| `auth_env` | Optional. Environment variables that authenticate the harness when it has no login of its own in the session's home (`hermes`: `("OPENROUTER_API_KEY",)`). `woltspace doctor` reads it; nothing else needs to know. |
| `experimental` | Optional `True` while a harness is offered but not yet proven by real use. `GET /harnesses` exposes it and every engine picker labels it. |
| `auth_file` | Path (relative to the per-wolt HOME) where credentials live. `claude`: `.claude/.credentials.json`; `codex`: `.codex/auth.json`. Used by boot auth checks. |
| `preset_session_id` | `True` if the CLI accepts a session id *you* generate at spawn (`claude --session-id <uuid>`). `False` if it assigns its own (`codex`, `opencode`). |
| `discover_session_id` | `None` when `preset_session_id` is `True`. Otherwise a function `(session_data, since) -> str | None` that finds the id the agent assigned, by watching where it writes session state on disk (see the session-id story). |
| `paste_settle` | Seconds to wait between pasting a message and sending Enter, for human-attachable TUIs. `claude`: `0.5` (it drops an Enter that lands while it attaches pasted image paths); `codex`: `0.5` (its TUI folds an immediate Enter into the paste). Tune this live — it breaks silently. |
| `prompt_via_paste` | `True` if the CLI **can't** reliably take the opening prompt on the command line, so it must be pasted into the TUI after boot instead. Default (absent) = pass the prompt on the CLI like `claude`/`codex`. `opencode`: `True` (see the opencode gotcha below). |
| `tui_ready_marker` | Only read when `prompt_via_paste` is `True`: a substring that appears in the pane once the TUI has painted and is accepting input (e.g. a footer hint bar). `deliver_boot_prompt` waits for this — after it's been *absent* at least once — before pasting. `opencode`: `"ctrl+p commands"`. Re-check the string when bumping the CLI version. |
| `input_ready_marker` | Optional text in the visible composer before a session accepts pasted input. Also used for boot-paste readiness when no `tui_ready_marker` is set. Antigravity uses its shortcut footer, which is absent during workspace trust, sign-in and command confirmation. |
| `preserve_boot_prompt_newlines` | Set when the boot-paste path should pass multiline text through unchanged. Check that the CLI accepts bracketed paste as one message. |
| `leading_slash_opens_palette` | `True` if a pasted message starting with `/` opens the TUI's command palette instead of submitting. When set, `_guard_paste_text` prepends a space so the message sends as literal text (our skills are invoked as `/name`). `opencode`: `True`. |

`build_command(harness, mode, **kwargs)` dispatches to your `command` builder; `creature_model(harness, tier)` reads `models`; `session_has_agent_process(...)` reads `process_names`. Study `_claude_command` (preset id, simple flags) and `_codex_command` (discovered id, approval-bypass flag) as the two shapes to copy from.

## The wrapper script contract

The command builder points at a wrapper (`wclaude`, `wcodex`, …) instead of the bare binary. The wrapper is what makes a shared container image behave per-wolt. Every wrapper does the same jobs — read one and copy it:

- **Per-wolt HOME.** Derive the wolt root from `$PWD` (`/workspace/wolts/<name>/…`) and `export HOME` to it, so the agent's config, sessions, and history land under that wolt and nowhere else. Point whatever env vars the agent uses for its config/data/state dirs at the wolt too (`CODEX_HOME`; opencode uses `XDG_DATA_HOME`/`XDG_CONFIG_HOME`).
- **Auth self-heal from a shared seed.** Credentials are copied — never symlinked — from a shared seed in the mount (`wolts/.codex/auth.json`, `wolts/.claude/.credentials.json`) into the per-wolt location on first run. Symlinks break because agents rewrite the file atomically on token refresh (see gotchas).
- **Instructions symlink.** Symlink the agent's instructions filename to the wolt's `CLAUDE.md` so one source of truth survives a harness switch.
- **Skills.** Wire the agent's skill directory to the wolt's `.claude/skills` (codex reads `.agents/skills`; opencode reads `~/.claude/skills` natively, so nothing is needed). In container mode the wrapper lays that bridge; `ensure_platform_skills` lays it too, so a native wolt gets one as well. The platform re-delivers skills every boot.
- **Config / trust preseed.** If the agent shows a blocking trust/approval dialog on first launch in a directory, preseed its config to pre-trust the working dir so a headless spawn doesn't hang (see gotchas).

Then `exec <binary> "$@"`. Mark the script executable and drop it in `container/bin/`.

## The session-id story: preset vs discover

Resume needs a stable id. Two patterns:

**Preset (claude).** The CLI takes an id you generate. Set `preset_session_id: True`; `prepare_session_command` mints a UUID at spawn, stamps it on the session as `harness_session_id`, and passes it via your spawn flag. Resume just replays it. `discover_session_id` is `None`. This is the easy path — use it if your CLI supports it.

**Discover (codex, opencode).** The CLI assigns its own id and writes it to disk; you can't preset one. Set `preset_session_id: False` and provide a `discover_session_id(session_data, since)` function. After spawn, `run-session.sh` fires `session-reg discover-id` in the background, which polls your function until the id appears, then stamps `harness_session_id` so resume works.

To implement `discover_session_id`: find where the agent writes new session/rollout files (codex: `$CODEX_HOME/sessions/**/rollout-*.jsonl`; opencode: `$XDG_DATA_HOME/opencode/storage/session/**/ses_*.json`), glob for files modified after `since`, extract the id from the filename with a regex, and return the newest. Under concurrent sessions of the same wolt, disambiguate by reading each file's recorded working directory and preferring the one that matches `session_data["dir"]`. Fall back to newest-by-mtime. Copy `_codex_discover_session_id` — it does exactly this.

## Gotchas we learned the hard way

- **Trust / approval dialogs block headless spawns.** Codex shows a trust-this-directory prompt even with its sandbox-bypass flag; unhandled, it hangs a spawned session forever. Preseed the agent's config to trust the wolt dir (codex writes `[projects."<dir>"] trust_level = "trusted"` into `config.toml`). Check for this the first time you bench a new agent — it won't show up in tests.
- **Login-shell PATH stripping.** If the agent runs model commands through a login shell (`bash -lc`), the shell rebuilds `PATH` from `/etc/profile` and drops the woltspace bins, so `notify`/`push-view`/`session-reg` become "command not found". Two fixes are already in place: `/etc/profile.d/woltspace-path.sh` restores the bins for every login shell, and codex additionally sets `shell_environment_policy inherit = "all"` in its config. If your agent uses a curated environment, set its equivalent in the wrapper.
- **Paste, then submit.** The only universal transport for human-attachable sessions is the tmux paste dance: set-buffer + `paste-buffer -p`, then a separate Enter keystroke. `-p` sends a bracketed paste (ESC[200~ ... ESC[201~) to any TUI that enabled bracketed-paste mode, so the TUI knows exactly where the message ends and the Enter that follows is unambiguously a submit. Without it, a TUI has to guess the paste from input timing and can fold the Enter into the paste as a newline, leaving the message unsent in the composer. `paste_settle` adds a pause before that Enter for a TUI that still needs one. Bench the paste-then-submit flow live against the real TUI: this fails silently, never in a unit test.
- **Opening prompt on the CLI vs. paste (`prompt_via_paste`).** `claude` and `codex` accept the opening prompt as a CLI argument and honor `--model` before running it. `opencode`'s interactive TUI does neither reliably: (1) it dispatches the CLI `--prompt` on a different async path than model resolution, so on a cold model cache the first message runs on whatever provider resolved *first* — in woltspace that's the tunnel-scoped `CLOUDFLARE_API_TOKEN` mis-registered as a Workers-AI provider, which then 401s, instead of the pinned model; and (2) a message starting with `/` opens the TUI's command palette and never submits (typed, pasted, or via `--prompt`), which collides with our `/skillname` boot invocation. (`opencode run <msg>` — the *headless* one-shot — has neither problem, but it exits after replying, so it can't back an attachable session.) The fix is generic and flag-gated so it touches nothing else: set `prompt_via_paste: True` + `tui_ready_marker` + `leading_slash_opens_palette`, and `prepare_session_command` stamps the assembled prompt as `pending_boot_prompt` (omitting the CLI prompt) while `run-session.sh` backgrounds `session-reg deliver-prompt` → `deliver_boot_prompt`, which waits for the pane to paint, then pastes (space-guarding a leading slash). If the TUI dies before painting, the stamp is preserved so a `--resume` respawn redelivers it. The wrapper also warms the model catalog cache (`opencode models`) on a wolt's first boot so `--model` resolves from the start. This is an opencode TUI limitation, not a woltspace one — worth an upstream issue on the model-resolution race.
- **Instructions file + skills symlinks.** Agents disagree on the instructions filename (`CLAUDE.md` vs `AGENTS.md`) and where skills live. Symlink the agent's expectations onto the wolt's already-synced files so a wolt keeps its instructions and skills across a harness switch, for free.
- **Auth refresh copies go stale.** Auth files with rotating refresh tokens are the subtle one. Copying a seed once per wolt can drift if the agent refreshes tokens and the copies diverge — you may end up wanting a single shared auth dir instead of per-wolt copies. Decide this during live auth testing; it's not visible offline.
- **Model identifiers drift.** Whatever you put in `models` will bit-rot as the provider renames models. Mark them clearly and confirm the live set with the agent's own model-listing command rather than trusting docs.

## Experimental harnesses: known limits

- **Antigravity** (tested with `agy` 1.5.15) is available on native lodges and in the container. Install
  and sign in through the Google CLI using the OS account that runs Woltspace.
  In the container, `agy` is baked into the image and has no keyring, so it keeps
  its OAuth token as a file under `~/.gemini`, which the image links to
  `<wolts>/.gemini` so the login survives rebuilds. Sign in once with
  `docker exec -it -u node woltspace bash -lc 'cd /workspace/wolts/<wolt> && agy'`
  (open the printed URL on the host and paste the code back). The container
  offers Bypass only: Auto's terminal sandbox is untested there.
  Complete first-run setup and review any workspace trust prompt in the terminal.
  Select Antigravity in the engine picker or set `"harness": "antigravity"` in the
  wolt's manifest. Use `agy models` to check which model IDs your account offers.
  Woltspace supports Ask, Auto, and Bypass on native lodges via process-scoped
  `--settings` (never modifying `~/.gemini/antigravity-cli/settings.json`):
  Ask pins `agentMode=""` and `toolPermission="request-review"`; Auto passes
  `--mode auto` with the terminal sandbox enabled (and `toolPermission="request-review"`
  so standalone `always-proceed` cannot escalate it and unsupported accounts/hosts
  fall back to Ask rather than silently escalating); Bypass passes
  `--dangerously-skip-permissions` with `accept-edits` and `always-proceed`
  settings, while explicit CLI `deny` rules in the owner's config still apply.
  The CLI keeps conversation history in the owner's home (`~/.gemini/antigravity-cli/`).
  When `"sessions": {"archive": true}` is enabled, `woltspace backup sessions`
  archives lodge-owned conversations (`brain/<uuid>/**`, WAL-safe snapshots of
  `conversations/<uuid>.db`, and `annotations/<uuid>.pbtxt`) without copying
  shared CLI state (`conversation_summaries.db`, `settings.json`, `history.jsonl`).
  A status-line callback scoped to each launch records its first conversation UUID
  after initialization. Resume uses that UUID. The launch needs a captured UUID
  before it can be resumed after exit.
  Woltspace holds the opening prompt until the composer is visible. IWCL and
  the default inbox delivery use the same composer check before pasting.
  A lodge using native inbox hints can still read queued mail in Antigravity with
  `woltspace inbox fetch`. Enable paste hints for automatic terminal delivery.
  Copy delivery uses the wolt's `.agents/skills` bridge. Plugin delivery points
  the boot prompt directly to the linked platform `SKILL.md`.
  [Google CLI reference](https://antigravity.google/docs/cli/reference/) ·
  [Status-line callback](https://antigravity.google/docs/cli/statusline/)
- **Pi** (1.1.0): runs with `--no-approve`, so a working folder's `.pi` resources (extensions, settings, skills) never load: with `--approve`, a cloned repo's `.pi/extensions` would run as code. The wolt's own skills come in through `--skill` (wpi). Natively Pi shares the owner's `~/.pi`, sessions included. Needs Node 22.19+. Not in the container image.
- **Hermes** (0.19.0): one Hermes home per wolt (`<wolt>/.hermes`), even natively, because Hermes keeps a persona and memory there. whermes rewrites its `config.yaml` every start (skills, memory off, queued input). Authenticates from `OPENROUTER_API_KEY` in the lodge environment. Its session id is discovered from `state.db`; two sessions of one wolt started within ~5 s in the same folder can swap ids. Native only; not in the container image.
- Neither has been run from Telegram/Slack-started sessions or under plugin skill delivery yet.

## What the lodge needs from a running engine

Everything above is about launching an engine. This section is about what the lodge does with a session while it runs. For a new engine, answer every row: how it is done, or that the engine cannot do it. A row an engine cannot answer is a known gap, written down below, not a silent one.

| # | Primitive | What the lodge needs from the engine |
|---|---|---|
| 1 | **Launch** | A command line: model, working folder, opening prompt. Wrapper script for per-wolt home, login, skills. |
| 2 | **Resume** | A stable conversation id: one we choose, or one we can find after start. |
| 3 | **Approval level** | Flags for Ask, Auto, Bypass. Say which levels exist; the lodge refuses the others. |
| 4 | **Login check** | A file or variable `woltspace doctor` can look at. |
| 5 | **Model list** | Tier defaults. Optional: a command that lists what the account may use. |
| 6 | **Wake** | A way to start a turn from outside without typing into the terminal (new mail). Fallback: paste. |
| 7 | **Ready** | A moment we can tell the engine accepts a wake, so waiting mail is delivered. |
| 8 | **Busy or idle** | Whether a turn is running, for the "working" sign and for rest. |
| 9 | **Prompt event** | Every prompt as it is submitted, with its text, whoever typed it. |
| 10 | **Turn-end event** | The end of every turn, with the last answer text. Also for turns that fail or are interrupted. |
| 11 | **Permission request** | Each tool approval the engine asks for, with an id, and a way to answer it from outside. |
| 12 | **Question dialog** | Each multiple-choice question the engine asks, and a way to answer it from outside. |

Rows 1 to 5 are the launch contract described above. Rows 6 to 8 are native delivery (`container/lib/native_adapters.py`, `container/lib/native/`). Rows 9 and 10 are the chat copy: what is typed in a session's terminal, and what it answers, show in its Lodge chat. Rows 11 and 12 are answering the engine from the chat.

### Rules that hold for every engine

- **One reporting shape.** Rows 9 and 10 go to the Lodge connector as the same two events Claude's hooks send (`UserPromptSubmit` with `prompt`, `Stop` with `last_assistant_message`), through `chat_mirror.report()`. The connector does not know which engine sent them.
- **The lodge's own lines are noted before they are sent.** The opening prompt and every wake hint are recorded with `chat_mirror.typed()`, so the connector can tell them from the owner's typing. An engine must not need its own filter for this.
- **A turn always ends.** An empty turn-end event is still sent, or the chat shows "working" forever.
- **Report the prompt before the answer.** If the prompt is reported after the session's own reply reached the chat, the answer is shown twice.
- **Never break the session.** Reporting runs beside the engine. Any failure is swallowed; a lodge that is down is ignored.
- **Only while switched on.** No stream is held and nothing is posted while `chat_mirror.enabled` is off.
- **Check what a field means across turns.** A hook field such as Antigravity's `lastUserInput` keeps its last value through turns that something else started. Report a prompt only when the engine shows a new one.
- **Prefer the engine's own events to reading the screen.** Hooks, an event stream, an extension API or a protocol we already speak. Screen scraping is the last resort.

### Where each engine stands

"In review" means an open pull request, not yet on main. Update this table in the pull request that changes a cell.

| Engine | Wake (6) | Prompt and turn end (9, 10) | Source of the events | Permission request (11) |
|---|---|---|---|---|
| Claude Code | hook | in review (#855, #874) | its hooks | in review (#826) |
| Codex | app-server | in review (#866) | app-server turns list | in review (#877): the app-server's approval requests |
| OpenCode 2 | HTTP | in review (#869) | the server's event stream | in review (#878): the server's permission events and reply endpoint |
| Pi | extension | in review (#870) | extension events | none: Pi has no approvals |
| Hermes | gateway | not working yet | the gateway wrapper | not started; the gateway emits an approval event |
| Antigravity | agentapi | in review (#875) | its hooks (`.agents/hooks.json`) and the transcript | a notice only, in review (#881): a hook can deny but cannot allow |

Question dialogs (12) are not started on any engine.

### Known gaps

- **Hermes** is the least proven engine. Its base support has open work (#816: the owner's own Hermes setup and keys, resume under native hints, interpreter discovery). A chat copy was written against the gateway wrapper and did not pass the live test; the cause is not yet known. Fix the base first, then rows 9 to 11.
- **Antigravity**'s chat copy registers its hooks in the session folder's `.agents/hooks.json`, the file #743 moved inbox delivery away from (it can show as a change in a tracked repository, and it holds an absolute path that goes stale). No per-launch way to register hooks was found. A new sign-in also has first-run screens, and each new folder asks for trust, in the terminal.
- **Antigravity's permission dialog cannot be answered from the chat.** Measured on 1.6.4: a `PreToolUse` hook that returns `allow`, with or without `permissionOverrides`, still leaves the terminal asking; only `deny` takes effect, and while a hook waits the terminal shows no dialog. So the chat only says that the terminal waits (#881), by reading the screen. An answer from the chat would need another way to run it, for example its ACP mode.
- **OpenCode's Ask level sets nothing.** The lodge gives OpenCode no setting at that level, so OpenCode's own config decides what asks. A reject in OpenCode ends the run.
- **Codex asks nobody by default.** At `on-request` its own reviewer decides; #877 sets `approvals_reviewer="user"` at the Ask level so the request reaches a person.
- **Pi on a native lodge** cannot be given to a new wolt from the Lodge page: creation is refused because Pi only offers Bypass, which needs a grant, and the grant needs the wolt to exist. Until that is fixed, make the wolt on another engine, grant it (`woltspace auto grant <wolt>`), and start its session on Pi.
- **OpenCode 1** (`opencode-ai`) is not supported natively: the lodge drives OpenCode 2 (`@opencode/cli`), which is a different package.
- **Events missed while a stream is down** (OpenCode) are not shown in the chat.
- **No per-engine "supported" flag yet.** On an engine without rows 9 and 10 the chat copy does nothing, and the app does not say so.

### How to prove rows 9 and 10

One live test, the same for every engine, in a clean container with a real session and the chat copy switched on:

1. A chat message is answered in the chat.
2. It is shown once.
3. A chat message to an idle session is answered.
4. It is shown once.
5. A line typed in the terminal is copied to the chat once.
6. The terminal answer is copied to the chat.
7. Switch off: the typed line is not copied.
8. Switch off: the answer is not copied.
9. No lodge text (opening prompt, wake hint) shows in the chat.

An engine supports the chat copy when all nine hold.

## Checklist: adding harness X

1. **Research the CLI.** Install method suitable for a Docker image (npm / curl / binary) and the binary name. Non-interactive/attachable invocation, the model-selection flag, and how to pass an opening prompt. The session model: does it preset or assign ids, and where on disk? Auth: how to log in, where credentials land, what's containerizable. Config: file location and format, any trust/approval dialog. Instructions file and skills support.
2. **Add the `HARNESSES` entry** in `container/lib/harnesses.py` — a `_x_command` builder, the fields above, and a `_x_discover_session_id` if it assigns its own ids. Mark anything you couldn't verify live with a clear `# UNVERIFIED:` comment.
3. **Write `container/bin/wx`** modeled on `wcodex`/`wclaude` (per-wolt HOME + config dirs, auth self-heal, instructions symlink, skills, config/trust preseed). `chmod +x` it.
4. **Add the Dockerfile install** — a build stage (for independent layer caching) or an inline `RUN`, matching how codex is installed, plus any ENV the agent needs. Give the stage the same `WOLTSPACE_ENGINES` case as the others, and add the name to the lists in the Dockerfile and `_engines_ok` in the `woltspace` launcher.
5. **Test.**
   - Offline: `uv run --extra test pytest test/ -k harness` — confirms the table is well-formed and the builders produce sane command lines.
   - Live bench: in a scratch tmux pane inside a running container, drive the wrapper by hand — `spawn`, attach, paste a message, confirm submit, let it write a session file, then `resume` and confirm it picks up the same conversation. This is where trust dialogs, paste timing, and session-id discovery reveal themselves.
   - Then rebuild the image from your branch and run a real session end to end (auth, spawn, resume) with the platform owner. Auth token-refresh staleness only shows up here.
6. **Answer the running-engine rows.** Fill in the table in "What the lodge needs from a running engine" for your engine: how each of rows 6 to 12 is done, or that it cannot be. Add what cannot be done to "Known gaps".
