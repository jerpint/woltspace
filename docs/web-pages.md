# The lodge's web pages

[The Lodge app](lodge-app.md) at `/` is the main web interface for chatting with wolts, managing
settings, connectors, schedules, apps, and teams. Alongside it, the server exposes a small set of
direct routes:

| Address | What is there |
| --- | --- |
| `/` | the Lodge app when the bundled `phone` connector is running; otherwise `templates/lodge_off.html` with recovery commands and a link to `/tui` |
| `/tui?session=NAME` | a session: its split-screen terminal beside the page it shows |
| `/wolt/<name>/site/` | a wolt's live static site |
| `/app/<name>/` | a running lodge app (served via `/apps` metadata) |

## A session's split view (`/tui`)

Opening a session shows its terminal on the left and, on the right, the wolt's site or whatever page it shows you.

- Drag the line between them to resize. "terminal" and "view" at the top show one side alone; press again for both.
  On a phone they switch between the two.
- A resting session wakes when you open it. A lost connection comes back by itself.
- A link to an outside site is shown as a card with its full address. "Open in new tab" opens it.
- Add `&view=session` to the address to open on the page side, or `&view=terminal` for the terminal alone.

## Teams owner host

When `WOLTSPACE_TEAMS_OWNER_HOST` is set, that dedicated hostname serves only the `/api/teams/*`
endpoints (all other paths return `404`).

## The Mac app

The Mac app starts Docker and a lodge for you and shows the Lodge app in a window. You build it from the
repository: [its README](https://github.com/jerpint/woltspace/blob/main/desktop/README.md) says how, and what
its menu does.
