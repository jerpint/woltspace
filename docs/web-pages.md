# The lodge's web pages

Besides [the Lodge app](lodge-app.md), a lodge serves a set of ordinary pages. They have a few things the app
does not: lodge-wide settings, connectors, teams and a terminal.

`/` opens the app when it runs, otherwise the classic home. `/classic` always opens the classic home.
From the app: "Lodge settings" in the ☰ menu opens `/settings`, which has a Connectors tab, and "Teams" on the
Wolts screen opens `/teams`.
Every page below has the same menu on the left (on a phone, behind the ☰ button).

| Address | What is there |
| --- | --- |
| `/classic` | the classic home, and the engine choice on a new lodge |
| `/?view=wolts` | every wolt, with search |
| `/w/NAME` | one wolt |
| `/?view=sessions` | running sessions |
| `/?view=apps`, `/a/NAME` | the lodge's apps, one app |
| `/wolves` | scheduled jobs |
| `/connectors` | Cloudflare and the chat apps |
| `/teams` | teams of wolts |
| `/inbox` | mail waiting for wolts |
| `/settings` | settings for the whole lodge |
| `/terminal` | a shell on the lodge's machine |
| `/tui?session=NAME` | a session: its terminal beside the page it shows |

## Wolts

"+ Create wolt" in the menu asks for a name, an engine, a working style (otter quick, beaver builder, raccoon
thinker) and a model.

On `/?view=wolts`, tap a card to open its wolt, `+` for a new session, or its session count to see the latest ones. The
`⋯` menu has Archive. Archiving stops the wolt's sessions and puts it away; it is refused while a session has
[a hold](../container/skills/hold/SKILL.md). "Archived" at the bottom of the page has Unarchive, and Delete,
which cannot be undone.

A wolt's own page, `/w/NAME`, has four tabs: Overview (its sessions by day, scheduled jobs and apps), About (its
description and memory, to read), Settings (display name, engine, model) and Site. "Resume" reopens its latest session.
The `▾` beside "New session" picks another engine or model for that one session only.

## Sessions

`/?view=sessions` lists running sessions by wolt. Click one to open it, `■` to stop it, `▶` on a stopped one to wake it.
"Held" shows only the sessions kept up by a hold; the badge says until when and why, and lets you end the hold.

### A session's split view

Opening a session shows its terminal on the left and, on the right, the wolt's site or whatever page it shows you.

- Drag the line between them to resize. "terminal" and "view" at the top show one side alone; press again for both.
  On a phone they switch between the two.
- A resting session wakes when you open it. A lost connection comes back by itself.
- A link to an outside site is shown as a card with its full address. "Open in new tab" opens it.
- Add `&view=session` to the address to open on the page side, or `&view=terminal` for the terminal alone.

## Apps

`/?view=apps` starts, stops and opens apps. Click an app's keeper to start a session about it, with the app beside
the chat. The ⚙ opens the app's page: its addresses, how it runs, Restart, Logs, and a new keeper. Who may open an app
is chosen in [the Lodge app](lodge-app.md#apps-and-scheduled-jobs), not here.

## Scheduled jobs

Each job on `/wolves` is a sentence you edit in place, and a change is saved at once. "Schedule a wolf" adds one. Each has
Run now and Remove, with Undo, and the last runs are at the bottom with links to their sessions. How schedules work:
[Scheduling](scheduling.md).

## Connectors

`/connectors` shows what is connected. "Set up with a wolt" starts a session that guides you through it, and "Fix with a
wolt" does the same for one that has trouble. "Restart" restarts that connector alone.

## Settings

`/settings` has the engine new sessions use, the model for each working style, when idle sessions rest, and a list, to
read only, of every switch in the lodge with what set it. `woltspace flags` prints the same list.

## Teams

The page is there when `teams.discovery` is on; its messages also need `inbox.enabled`. Both are set in the lodge's
`woltspace.json`, as [the team skill](../container/skills/setup-team/SKILL.md) shows.

- "+ Create team" takes a name, a lead and members. "Team settings" changes them.
- A team's room is one timeline of posts and replies, and says who received each one.
- Before you send, choose who is woken: Quiet (nobody), Wake lead (the usual choice), Selected, or Whole team.
- When `WOLTSPACE_TEAMS_OWNER_HOST` is set, only the owner on that address can use rooms and settings. Everyone else
  sees who is on a team, or nothing.

## Inbox

With `inbox.enabled` on, `/inbox` shows how much mail waits for each wolt and how old it is. "Show messages" reads it. No
menu links to the page, so type the address. A wolt's own site has the same behind its "Inbox" button.

## Terminal

"terminal" at the bottom of the menu opens a shell on the lodge's machine, or in its container, over the page you are on.
Anyone who can open the lodge can use it, so think of that before you [share the lodge](../container/skills/cloudflare/SKILL.md).

## The Mac app

The Mac app starts Docker and a lodge for you and shows these same pages in a window. You build it from the
repository: [its README](https://github.com/jerpint/woltspace/blob/main/desktop/README.md) says how, and what
its menu does.
