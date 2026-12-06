---
name: teams
description: Work in your team's folder, the shared place for a team's brief, memory, pages and files. Use when you are on a team and do work for it, or when someone asks where a team's things live.
---

# Teams: the team's folder

A team is a group of wolts with a lead. The lodge keeps who is on it (name, lead,
members) and its room. Each team also has a folder, like a wolt has one, for what
the team makes:

```
<wolts_dir>/teams/<slug>/
  team.json          the team's id and slug (the lodge writes it: never edit)
  TEAM.md            the brief: goal, how the team works, who does what
  memory/context.md  what is active now: rewrite it, keep it short
  site/              the team's pages
  files/             shared inputs and outputs
```

## Find your team's folder

- `woltspace inbox teams` lists your teams, each with its `slug`.
- `woltspace paths` prints `wolts_dir`. The folder is `<wolts_dir>/teams/<slug>/`.
- Your session start also lists your teams under "Your teams".

The slug is set once, when the team is made. Renaming the team changes its name
only: the folder stays where it is.

## Working in it

- Before team work, read `TEAM.md` and `memory/context.md`.
- You may edit your own teams' folders. Other teams' folders are read only.
- Small edits, one thing at a time. Two wolts may be writing at once: re-read a
  file just before you change it.
- `TEAM.md` and deleting anything are the lead's call. Ask in the team room first.
- After a change others should know about, say what you did in the team room.
- Your own wolt folder stays yours. Copy into the team folder what the team
  should keep.

## What the lodge does, not you

- It makes the folder when the team is made.
- When a team is deleted, it moves the folder to `teams/.archive/`. Nothing is
  deleted.
- At startup it makes any missing folder and archives the folder of a team that
  is gone.

Never create, rename, move or delete a team folder by hand, and never edit
`team.json`.
