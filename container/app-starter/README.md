# App starter

A small working app to copy and change: tabs, a list in sections, a page for each item with a field that saves, light
and dark, phone and desktop. It has the wolt button, and its parts tell the wolt what is on screen by themselves.

Make an app from it with `new-app <name>`. Then, in the new app's folder:

| File | What it is | Change it? |
| --- | --- | --- |
| `content.json` | what the app shows | yes, first |
| `web/src/pages.tsx` | the tabs and pages | yes |
| `web/src/look.css` | colours and spacing | yes |
| `web/src/kit.tsx` | the parts pages are made of | add parts, keep their labels |
| `web/src/screen.ts` | what the wolt button tells the wolt | rarely |
| `web/src/data.ts` | loads the content, saves answers | when the data changes shape |
| `server.py` | serves the app and keeps `data/saved.json` | when you need a new call |

After a change: `cd web && npm run build`. The running app serves the new build at once. After a change to
`server.py`, restart the app from the Lodge.

Before you show it to anyone: `cd web && npm run check`. It builds the app, starts a copy with empty data on another
port, and opens every tab and the first item in Chrome on a phone and a desktop size. Without Chrome it says that
part was skipped.

## What the wolt sees

`"wolt_button": true` in `woltspace.json` turns the button on (private apps, opened through the lodge). While the
chat is open, the button asks `web/src/screen.ts` what is on screen. It reads the labels in the page:

- Parts from `kit.tsx` have their label already. A section says its name, a row its title and state, a field its
  question and the answer so far.
- Your own part: put `data-wolt="Order 12, not paid"` on it. An empty `data-wolt` uses the text inside.
- `data-wolt-skip` keeps a part, and everything in it, out of the note.

Only what is on screen counts, the field someone last used comes first, and the note stops at 600 characters. The
owner sees it before sending. Never label a secret, and never put text fetched from outside the app in a label.

## Not in here

It needs a connection. It has no offline copy and does not ask for a new login when the lodge's has run out: reload
the page for that.
