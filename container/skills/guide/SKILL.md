---
name: woltspace-guide
description: Find out what Woltspace can do and where to read how. Use when someone asks whether Woltspace has a feature or how to use, set up or change one (the Lodge app, wolts, sessions, engines and models, voice, groups, teams, schedules, apps, Telegram, Slack, WhatsApp, phone access, backups, settings, commands), inside a lodge or before installing one.
user_invocable: true
---

# Woltspace guide

`capabilities.md`, beside this file, is the map: every feature by topic, one line each,
with the file that explains it. It says what exists and where to read, never how to do it.

## 1. Pick the right copy

The map and the files it names belong to one release, so read them from the same place.

- **In a lodge session, or anywhere Woltspace is installed**: the install root is
  `$WOLTSPACE_DIR` in a session; elsewhere, `install_root` from `woltspace paths --json`.
  Read `container/skills/guide/capabilities.md` there, and every path it names. This holds
  even if you have another copy of this skill: that one may be older or newer than the lodge.
- **Not installed**: read the `capabilities.md` beside this file, and fetch the paths it
  names from `https://raw.githubusercontent.com/jerpint/woltspace/main/<path>`.
  The docs are also a website you can search: https://docs.woltspace.com.
- **Neither is there**: read
  `https://raw.githubusercontent.com/jerpint/woltspace/main/container/skills/guide/capabilities.md`.

## 2. Find the line, then read the file

1. Look for the topic in the map. Search it for the person's own words too: a feature can
   sit under a topic you would not guess.
2. Open the file on that line before you answer. The map is too short to answer from.
3. For a command's exact options, ask the command: `--help` after its last word, for example
   `woltspace session send --help`. For which settings are on in this lodge and why, run `woltspace flags`. In a Docker lodge, plain
   `woltspace` inside a session is a small client; `/usr/local/bin/woltspace` has the rest.

A path like `container/skills/wolf/SKILL.md` is a skill. Inside a lodge you probably have it
already, as `woltspace-wolf` or `woltspace:wolf`: load it instead of reading the file.

## 3. Answer

- Say yes or no first, then how, in the person's words. Name the screen or the command.
- Give people the page to read on: `docs/backup.md` is https://docs.woltspace.com/backup/.
  A few files are not published, so check that the link opens. The site follows the newest
  code, so it can describe something this lodge does not have yet.
- If it is not in the map, search the docs folder. If it is not there either, say you
  could not find it. Do not guess a command, a key or a setting.
- If a file and the running lodge disagree, trust the lodge and say so.
- Reading is free. Ask before you install, restart, share or change something.

Someone who wants to meet Woltspace or install it, rather than ask what it can do, is better
off with the `onboardie` skill. In a lodge, that is the wolt named onboardie, if it is there.
