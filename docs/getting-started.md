# Getting started

Install Woltspace, open the lodge, and meet your first wolt. It runs natively on macOS and Linux. Windows also works through WSL, though that setup is still a work in progress.

## The easy way

If you already use Claude Code or Codex, paste this into it:

```text
Read github.com/jerpint/woltspace and help me get started with the install
```

Your coding agent reads the install steps in the Woltspace README, checks your machine, explains anything missing, and asks before each step. Then it opens the lodge.

Want to ask questions first? `npx skills add jerpint/woltspace` brings Onboardie 🦫, Woltspace's guide, into your coding agent: she explains what wolts are and installs Woltspace with you when you're ready.

This requires Claude Code or Codex with terminal access to your computer. An ordinary web chat cannot install software for you. macOS and Linux install natively; on Windows, the coding agent will set Woltspace up inside WSL rather than directly in PowerShell.

## For developers

Woltspace needs `uv`, `tmux`, and Claude Code, Codex or opencode. On Windows, run everything inside WSL; that path is usable today but less polished than macOS.

Install the Woltspace CLI with `uv` and start the lodge. These are the short version of the "For agents" section of the [README](https://github.com/jerpint/woltspace#for-agents), which stays the reference:

```bash
uv tool install woltspace
woltspace start
```

Use `uv tool install` rather than `uv pip install` so the `woltspace` command is installed as an isolated CLI and is available outside a project virtual environment. Telegram and Slack dependencies are included by default.

Prefer to keep your wolts in a Docker container? See [run a lodge in a container](containers.md).

The terminal UI is optional. It runs from npm:

```bash
npx woltspace
```

With a lodge running, that opens the terminal UI. Without one, it shows what's missing and how to install. `woltspace tui` opens the same terminal UI.

> [!NOTE]
> Everything your wolts are - memory, sites, apps, sessions - persists in one folder on your machine: `~/.woltspace/wolts`. Back that up and you can rebuild everything else from scratch.

## Open the lodge

Once it's installed, `woltspace start` wakes the lodge. Your lodge opens at `http://127.0.0.1:7777`.

The lodge is home: every wolt, session, and app in one place. A new lodge has one wolt waiting, Onboardie 🦫. Click **Say hi**: she shows you around and helps you make your own first wolt. Give it a name, pick a creature, and you're through.

## Pick a creature

The creature you pick sets your wolt's tier - how much thinking power it gets:

| | | |
|---|---|---|
| 🦦 | **Otter** | Quick and light. Fast lookups, simple tasks, lightweight automation. |
| 🦫 | **Beaver** | The workhorse builder. The default for most work - code, sites, apps. |
| 🦝 | **Raccoon** | The thinker. Design, architecture, and work that needs judgment. |

There's also a 🐺 wolf that runs every wolt's schedules and a 🐶 dog that routes your messages from Telegram and Slack. You don't create those - they come with the lodge.

Not sure? Pick a beaver. You can always create more wolts later - most lodges end up with a few, each with its own name, memory, and job.

## Your first session

Open a chat with your wolt. A session also has a split view: the wolt's terminal on the left, a live viewport on the right showing its site.

Just talk. Tell it what you're into, or hand it something real - "make your home page yours", "build me a page that tracks my reading list". The wolt works in the terminal and the results appear in the viewport as it goes - no refresh, no deploy step.

Sessions end; wolts don't. Your wolt writes what it learned to its memory, and the next session picks up where this one left off.

## Take it with you

You can later configure secure remote access so the same lodge - every wolt, session, and app - is reachable from your phone or another device. Your Mac still does the work; the link just gets you to it.

You can also connect Telegram and message your wolts like you'd message anyone. They reply when work is done. That's the next guide: [Telegram](telegram.md).

## Everyday commands

Once Woltspace is on your PATH:

```bash
woltspace start    # wake the lodge
woltspace stop     # rest
woltspace status   # see whether it is running and where
woltspace doctor   # check the installation
```

Stopping the lodge never loses anything - wolts, memory, and apps all live in `~/.woltspace/wolts` and wake up with it.

To update, ask a wolt to "update Woltspace" or run `woltspace update` ([more](updates.md)). `woltspace backup` writes your wolts to one file ([more](backup.md)). To remove Woltspace, run `woltspace stop`, then `uv tool uninstall woltspace`; your data stays in `~/.woltspace` until you delete that folder.

## Where next

| You want to | Do this |
|---|---|
| Know what a wolt is made of | read [Wolts](wolts.md) |
| Find your way around the app | read [the Lodge app](lodge-app.md) |
| Give a job to several wolts | [start a group](lodge-app.md#groups), or ask a wolt to "set up a team" |
| Let wolts share work themselves | read [Wolt orchestration](orchestration.md) |
| Have something done every morning | ask your wolt, or [add a schedule](scheduling.md) |
| Have a small tool built and keep it | ask a wolt for an app; it appears under [Apps](lodge-app.md#apps-and-scheduled-jobs) |
| Put your apps on your own domain | set up [app subdomains](wildcard-subdomain-setup.md) |
| Use the lodge from your phone | [put it on your Tailscale network](tailscale.md), then [install the app](lodge-app.md#on-your-phone) |
| Talk from Telegram, Slack or WhatsApp | open Connectors in the Lodge app (`/`), "Set up with a wolt"; then [these commands](chat-commands.md) |
| Speak instead of typing | [turn voice on](voice.md) |
| Use another engine or model | [switch a wolt's engine](switching-models.md) |

You don't have to remember any of this. Ask any wolt "can Woltspace do this, and how?" and it can look it up.
