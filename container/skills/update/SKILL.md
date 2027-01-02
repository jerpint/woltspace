---
name: update
description: Check or upgrade native Woltspace from a running lodge session using uv; review releases, handle consent, stop/start and verify recovery. Container lifecycle belongs to host tooling.
user_invocable: true
---

# Update Woltspace

Use `woltspace update` as the thin, uv-backed mechanical wrapper. This workflow updates the Python package only; the separate npm `@woltspace/tui` is outside its scope. Manual update instructions: `$WOLTSPACE_DIR/docs/updates.md`.

## Review and authorize

You are the owner's default upgrade route. Check the installed release and the one you would choose, read its notes and migration guide, take a backup fit for the change (`woltspace backup`), get the owner's consent, run only the approved native or host steps, then verify health.

Start with `woltspace update --check`. It stays on the installed X.Y line; a `newer_line` in its output is a migration, installed only with an exact `--version` after its migration guide is read and the owner agrees. A container lodge's `rebuild` keeps the same rule and asks for `--version` when the installed release is unknown. Review the target's PyPI availability/withdrawal state, all crossed GitHub release notes (`vVERSION`) and migrations under `container/migrations/` at the reviewed release commit. Never infer migration absence from a patch version or downgrade: installing older code cannot reverse migrations. If context cannot be verified, report the gap.

A check is not installation consent. Summarize the chosen version, breaking behavior, migration actions and downtime. Obtain approval unless applicable standing permission already covers it. New incompatible requirements need human input.

## Upgrade from the session

Ensure the command addresses the installed native CLI and same lodge environment, not a checkout or container runtime. It refuses source/pip/custom uv recipes rather than replacing them with a registry install. Containers remain a host-tooling responsibility.

Record current `woltspace status --json`, especially running state, connector diagnostics and session adoption. Report pre-existing degradation. A running update briefly takes the control plane, tunnel and connectors offline; tmux sessions survive. Existing sessions retain loaded instructions, while new sessions receive newly synced skills.

After review and consent, run the exact chosen version:

```sh
woltspace update --version VERSION --yes
```

The command revalidates yanked and downgrade boundaries, stops only a running native lodge, installs the exact version through uv, and restarts using the newly installed executable. It attempts restart even when installation fails. An initially stopped lodge remains stopped. Do not blindly retry or claim rollback.

`notify` uses the lodge API and is unavailable during the outage. Hold the report until restart rather than treating that expected failure as a new fault.

## Check and report

Read the command's final old/new version, health and degradation report. It rechecks startup every five seconds for up to thirty seconds. Distinguish prior conditions, transient startup and new errors; a sticky connector flag alone is not proof of an outage.

Migration instructions are not executed by uv. Carry out only actions covered by user permission and workspace rules, and report the rest as pending. Package installation does not mean migrations are done, and do not promise a rollback after a migration changed the lodge's data.

Known limit: the restarted lodge gets the environment of whatever ran the update, not of the shell that first started it. This holds for an update from a session and for the Lodge page's "Update now", whose connector runs with a small environment. A setting that was only exported in that shell (an API key, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `WOLTSPACE_ALLOWED_HOSTS`) can be gone afterwards, and new sessions may then sign in differently or not at all. Settings in the `.env` of the lodge's data folder are kept. After an update, check that a new session still starts signed in; when a setting is missing, tell the owner which one, and that it belongs in `.env` followed by `woltspace restart`.

If the old release predates `woltspace update`, follow the manual uv procedure in the linked documentation once. External/container lodges stay with host tooling.

To restart the lodge without updating it (after a configuration change), run `woltspace restart`. It keeps the same host and port and reports health the same way.

To restart one connector after its program changed, run `woltspace connector restart NAME` (NAME as `woltspace status` and the Connectors page show it). The lodge, its sessions and the other connectors stay up. A change to the connector's entry in `config.json`, including turning it on or off, still takes `woltspace restart`.
