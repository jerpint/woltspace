# What Woltspace can do

One line per feature: what it is, then where to read. Paths start at the install root, or at
the root of the repository (see `SKILL.md` for which copy to use). No options or values here:
they live in the file named, or in the command's own help.

## 1. Install, start and update

- From install to a first wolt, told for people: `docs/getting-started.md`
- What Woltspace is, how to install and remove it: `README.md` on [GitHub](https://github.com/jerpint/woltspace/blob/main/README.md)
- First run on your own machine, step by step, with fixes for common trouble: `docs/native-first-run.md`
- Native or Docker, and what differs: `docs/native-and-container.md`
- Run a lodge in a container: start, update, several lodges, stay signed in, follow the latest `main`, disk space (`WOLTSPACE_ENV_FILE`, `WOLTSPACE_ENGINES`): `docs/containers.md`
- `woltspace start`, `woltspace stop`, `woltspace status`, `woltspace serve`: run the lodge and see how it is: `docs/native-first-run.md`
- `woltspace restart`: stop and start on the same address: `docs/updates.md`, "Restart"
- `woltspace doctor`: check what the machine is missing: `docs/native-first-run.md`, "4. Preflight"
- `woltspace paths`: where the lodge keeps its data and its install: `docs/native-first-run.md`
- `woltspace update`: check for a release and install it: `container/skills/update/SKILL.md`
- Starter wolts on a new lodge (`WOLTSPACE_STARTER_SEED`): `docs/environment.md`, "The install and the control plane"
- Docker image options: a lodge without root (`WOLTSPACE_NODE_SUDO`), fixed Claude settings (`WOLTSPACE_CLAUDE_MANAGED_SETTINGS`), a build from a checkout (`WOLTSPACE_LOCAL`), setup without questions (`WOLTSPACE_NONINTERACTIVE`): `docs/environment.md`, "Host launcher and image build"
- `woltspace container-entrypoint`: what the Docker image runs, not for people: `docs/native-and-container.md`, "Container"

## 2. Wolts

- Make a wolt, first session: `container/skills/create-wolt/SKILL.md`
- Creatures and sizes, custom creatures (`woltspace creature`): `container/skills/creatures/SKILL.md` and `docs/custom-creatures.md`
- Make, change or archive one from its card: `docs/lodge-app.md`, "Your wolts"
- Hats: `docs/wolt-look.md`
- Archive, bring back or delete wolts (`woltspace wolt`): `container/skills/setup-team/SKILL.md`, "Undo"
- Share wolts, apps and skills as a folder or repo, or install someone else's (`woltspace seed`): `docs/colony-seeds.md`
- Check a seed for private details before sharing: `container/skills/seed-review/SKILL.md`
- Turn a pile of notes into memory files: `container/skills/organize-context/SKILL.md`

## 3. Sessions

- Start a session and send it messages (`woltspace session`): `container/skills/iwcl/SKILL.md`
- How a session begins and learns who it is: `container/skills/start-chat/SKILL.md`
- Idle sessions rest by themselves (`sessions.idle_timeout_seconds`), and a hold keeps one up: `container/skills/hold/SKILL.md`
- The process that rests idle sessions (`channels.vulture.enabled`): `docs/environment.md`, "Connectors and surfaces"
- Let a wolt work without asking (`woltspace auto`, `sessions.default_execution_policy`): `docs/native-and-container.md`, "Auto — letting a wolt work unattended"
- Leave a short note of what a session did: `container/skills/session-summary/SKILL.md`

## 4. Engines, models and effort

- Six engines: `claude` (Claude Code), `codex`, `opencode`, `pi`, `hermes`, `antigravity`; pick one per wolt or for the lodge, and pick models: `docs/switching-models.md`
- Thinking effort: `container/skills/engine-settings/SKILL.md`
- Known limits of the experimental engines, and adding a new one: `docs/adding-a-harness.md`

## 5. The Lodge app

- The chat app a lodge opens with (connector `phone`, on by default). Writing in it as a wolt: buttons, files, pages, voice, reactions: `container/connectors/phone/skill/SKILL.md`
- What a person can do in it, and its keys: `docs/lodge-app.md`
- Start, stop, resume or rename a chat, and pick a new session's model: `docs/lodge-app.md`, "Chats and sessions"
- Slash commands in the app: `docs/lodge-app.md`, "Shortcuts and commands"
- Reactions, pictures, files and pages: `docs/lodge-app.md`, "Read and answer"
- Install it and get notifications: `docs/lodge-app.md`, "On your phone"

## 6. Groups

- Start a group, name who answers, pause a wolt in it: `docs/lodge-app.md`, "Groups"
- Group chats of several wolts with you, opened by a wolt: `container/connectors/phone/skill/SKILL.md`, "Opening a group"

## 7. Voice

- Voice notes in, written down for the wolt (`woltspace transcription`): OpenAI or any server like it (`transcriptions`), Google Gemini (`gemini`), or a model on your own machine: `docs/voice.md`
- Wolts that speak (`woltspace speech`): the same choice, OpenAI-style (`speech`) or `gemini`, and a voice per wolt: `docs/voice.md`
- Send a voice note from a session: `container/skills/notify/SKILL.md`, "Send a voice note"

## 8. Messages, files, pages and sites

- Send the owner a message, a file or audio: `container/skills/notify/SKILL.md`
- Each wolt's own website, its menu and its look (`WOLTSPACE_SITE_SHELL` for the lodge, `shell` for one wolt): `container/skills/site/SKILL.md`
- Ask a wolt about a page of its site, from the page (`page_lodge_chat.enabled`, `WOLTSPACE_PAGE_LODGE_CHAT`): `docs/lodge-app.md`, "Ask about a page of a wolt's site"
- Show a page beside the terminal: `container/skills/viewport/SKILL.md`
- What you can do in that split view: `docs/web-pages.md`, "A session's split view"

## 9. Chat apps

- Commands you can type (`/wolt`, `/new`, `/sessions` and more), and the dog: `docs/chat-commands.md`
- Telegram (`telegram`, `channels.telegram.enabled`): `container/skills/setup-telegram/SKILL.md`
- Slack (`slack`, `channels.slack.enabled`): `container/skills/setup-slack/SKILL.md` and `docs/slack-dm-agent-mvp.md`
- WhatsApp (`whatsapp`, `channels.whatsapp.enabled`, `woltspace whatsapp`): `container/skills/setup-whatsapp/SKILL.md` and `docs/whatsapp-agent-platform.md`
- Restart one connector (`woltspace connector`), write your own, reload it as you edit (`DEV_MODE`): `docs/connectors.md`

## 10. Teams and wolt-to-wolt messages

- Wolts message each other: `container/skills/iwcl/SKILL.md`; told for people: `docs/orchestration.md`
- Set up a team with a lead (`teams.discovery`): `container/skills/setup-team/SKILL.md`
- A team's room in the browser, and who a post wakes: `docs/web-pages.md`, "Teams"
- A team's shared folder: `container/skills/teams/SKILL.md`
- The lodge inbox, mail that waits for a wolt (`woltspace inbox`, `inbox.enabled`, `inbox.native_hints`): `container/skills/setup-team/SKILL.md`, "1. Check the lodge"
- Keep a history of messages (`conversation_log.enabled`): `docs/conversation-history.md`
- Read the waiting mail in the browser: `docs/web-pages.md`, "Inbox"
- Who may manage teams from outside (`WOLTSPACE_TEAMS_OWNER_HOST`): `docs/web-pages.md`, "Teams"

## 11. Scheduled jobs

- Run something on a schedule or once later (`woltspace wolf`, `channels.wolf.enabled`), get a ping after it (`notify`), run a missed one (`catch_up`): `container/skills/wolf/SKILL.md`
- The same, told for people: `docs/scheduling.md`
- The clock schedules use: `docs/environment.md`, "Time zone"

## 12. Apps

- Start a new app: `container/skills/new-app/SKILL.md`
- Run apps (`woltspace app`): `container/skills/apps/SKILL.md`
- Who can open an app, and what is in the way (`woltspace app access`); invite people by email (`woltspace app share`); public links (`WOLTSPACE_SHARING_ENABLED`, `public`): `container/skills/apps/SKILL.md`, "Who can open an app"
- Let someone open one of your apps (`woltspace app share`), step by step for people: `docs/share-an-app.md`
- A web address for each app: `docs/wildcard-subdomain-setup.md`

## 13. Reach the lodge from elsewhere

- From your phone over Tailscale: `container/skills/tailscale/SKILL.md` and `docs/tailscale.md`
- Over Cloudflare (`WOLTSPACE_PUBLIC_TUNNEL`), with a login in front (`woltspace access setup`), a way back in when locked out, and who may enter: `container/skills/cloudflare/SKILL.md`
- Let a wolt work on another machine over SSH (`woltspace dig`): `container/skills/digging/SKILL.md` and `docs/digging.md`

## 14. Backup and restore

- Copy the lodge and bring it back (`woltspace backup`, `woltspace restore`), encrypted if you want (`WOLTSPACE_BACKUP_AGE_RECIPIENT`): `docs/backup.md`
- Keep every session's transcript (`sessions.archive`, `woltspace restore-sessions`): `docs/backup.md`, "The session archive"
- Nightly copies off the machine: `container/skills/setup-backup/SKILL.md`

## 15. Settings and commands

- Every `woltspace` command, and which copy of it you have: `docs/cli.md`
- Settings for the whole lodge, in the browser: `docs/web-pages.md`, "Settings"
- Which switches are on, and what set them: run `woltspace flags`
- Environment variables: `docs/environment.md`
- The settings files and their keys: `docs/environment.md`, "The two settings files"
- Two lodges on one data folder (`WOLTSPACE_ALLOW_SHARED_DATA_ROOT`): `docs/native-and-container.md`, "Sharing a data root"
- Read the lodge's own records (`woltspace db`): ask the command for help
- Which skills a wolt can use, your own included, and where to put one: `docs/skills.md`
- Skills every wolt shares: `container/skills/lodge-skills/SKILL.md` and `docs/shared-skills.md`
- How Woltspace's own skills reach a wolt (`skills_delivery`): `docs/skills-delivery.md`
- Wolts acting on GitHub under a bot's name: `container/skills/setup-github/SKILL.md`

## 16. Web pages, terminal and Mac app

- Every page of the lodge and its address: `docs/web-pages.md`
- A shell on the lodge's machine, in the browser: `docs/web-pages.md`, "Terminal"
- Terminal cockpit (`woltspace tui`): [its README](https://github.com/jerpint/woltspace/blob/main/tui/README.md)
- Mac app: [its README](https://github.com/jerpint/woltspace/blob/main/desktop/README.md)

## Working on Woltspace itself

- Fix or add something and open a pull request: `container/skills/contribute/SKILL.md` and `docs/testing.md`
- What changed in the latest release: `docs/release-notes.md`
