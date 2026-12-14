# Woltspace 0.6.4

Python **0.6.4** is a patch on the 0.6 line. The separately distributed
**@woltspace/tui remains at 0.6.0**; no npm release is required.

A lodge on 0.6.x moves with a plain `woltspace update`. lodge.db is not
changed: no new tables, columns or schema mark. Coming from 0.5? Read the
[0.6.0 notes](https://github.com/jerpint/woltspace/releases/tag/v0.6.0) and
the migration guide, `container/migrations/v0.6.0.md`, first.

## Before you update: on/off values

Every on/off value the lodge reads now follows one rule: on is `true`, `1`,
`yes` or `on`; off is `false`, `0`, `no` or `off` (any case, spaces ignored).
Anything else means the feature's default, and `woltspace flags` notes the
value it did not understand. Most lodges see no difference. The values whose
meaning moves:

- **`"enabled"` in `config.json` channels** (wolf, vulture, Telegram, Slack,
  WhatsApp): the text `"false"`, `"no"`, `"off"` or `"0"` used to turn a
  channel **on**; it now turns it off. An empty or unknown value (`null`,
  `""`, `"maybe"`) now means the default: wolf and vulture on, connectors
  off.
- **`WOLTSPACE_WOLF`, `WOLTSPACE_VULTURE`**: an empty or unknown value used to
  turn them off; it is now ignored, and `config.json` (else on) decides.
- **`ENABLE_TELEGRAM_BOT`, `ENABLE_SLACK_BOT`, `ENABLE_WHATSAPP_AGENT`**: an
  empty or unknown value no longer forces the connector off.
- **A wolf's `catch_up`**: `"false"`, `"no"`, `"off"`, `"0"` or `0` now means
  no catch-up.
- **An app's `public`**: `"t"` and `"y"` no longer make an app public. An
  unknown value no longer stops the manifest loading; the app is not public.
- **`sessions.idle_timeout_seconds`**: a value other than null, 3600, 14400 or
  86400 now means one day, the default (before: never close). Since then the
  setting takes any whole number of hours, in seconds, from one hour to a year.

If you set any of these by hand, check them with `woltspace flags` after the
update. `WOLTSPACE_PUBLIC_TUNNEL` keeps its stricter rule: only `true` opens
a tunnel (#753).

## The lodge

- **Pages on app addresses answer faster.** To find an app's port, the lodge
  listed every running app on each proxied request, on its main loop, so a
  page polling an app could slow the whole lodge. It now looks up only the
  app asked for, off the main loop, and keeps the port for 3 seconds. On one
  busy lodge, lodge page requests went from 1–5 s to under 0.25 s (#755).
- **Less memory at start.** The lodge server no longer loads the bot's LLM
  library until the bot's first completion, about 225 MB less at boot (#747).
- **Stopped sessions leave nothing running.** Stopping a session now also
  stops helper processes that had detached from it (MCP servers, language
  servers). The vulture cleans up leftover stopped and archived terminals, and
  reaps a session idle for 24 hours that has no conversation it could resume
  (for example one stuck at a sign-in prompt). New terminals keep 10,000 lines
  of scrollback instead of 50,000; `tmux.conf.local` still wins (#745).
- **The terminal on its own.** `/tui?session=X&view=terminal` shows only the
  session's terminal, for pages that frame it next to their own chat. Plain
  `/tui` is unchanged (#749).

## Mail and connectors

- **A busy wolt no longer misses its mail.** When a session stays busy for a
  long time, the lodge keeps checking it, more and more slowly (up to every 5
  minutes, for about 12 hours), and delivers the mail hint once it takes
  input again (#729).
- **An owner's name matches in any case.** A connector that sent `ana` for an
  owner listed as `Ana` had every message dropped. Names now compare without
  case or surrounding spaces. A sender the lodge does not know gets one line,
  `not sent: this lodge does not know you as an owner`, instead of silence
  (#744).

## Harnesses

- **Large boot memory reaches the session.** On engines that get their opening
  prompt pasted (Antigravity, OpenCode, Hermes), a wolt whose boot memory was
  over about 16 KB started with no prompt. It now gets it (#741).
- **Antigravity gets its mail natively.** Inbox hints reach an Antigravity
  session through `agy agentapi`, busy or idle, instead of being pasted into
  its terminal (#743).
- **Antigravity sign-in in containers.** Sign in once with `agy` from a folder
  outside any wolt; each Antigravity wolt gets its own `~/.gemini` seeded from
  that sign-in, and it survives an image rebuild. Re-signing in now reaches
  every wolt automatically; deleting a wolt's
  `<wolt>/.gemini/antigravity-cli/antigravity-oauth-token` still forces a
  re-seed. Backups leave the credential out (#742).

## Container lodges

- **Log rotation and an optional memory cap.** The host launcher rotates the
  container's logs (20 MB, 3 files) where the logging driver allows, and
  `WOLTSPACE_DOCKER_MEMORY` (for example `4g`) caps the container's memory.
  See `docs/environment.md` (#746).

## Contributing

- **An end-to-end mail test for the open harnesses.**
  `test/e2e/harness_iwcl/run.sh` boots OpenCode, Pi and Hermes wolts in a
  throwaway container and checks that each one receives and answers mail
  (#734).

## Upgrade notes

```sh
woltspace update
```

Native upgrades stop and restart the control plane while preserving tmux
sessions. A container lodge rebuilds from the host with
`woltspace rebuild --version 0.6.4`.

After upgrading, verify the lodge is healthy and the on/off values read as
you expect:

```sh
woltspace status
woltspace flags
```

### Going back to 0.6.3

lodge.db needs nothing: 0.6.3 opens it as is. On/off values go back to the
0.6.3 readings listed above.

The known issues listed in the 0.6.0 notes still apply.
