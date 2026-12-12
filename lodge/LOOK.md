# Changing the look of the phone

For a wolt asked to change how the phone looks: a colour, the background, a font. The rule: one default for everyone,
kept in one named place, easy to change. Changing the look never touches delivery, login or history.

## Where the look lives

`lodge/src/index.css`, the `@theme` block at the top. Change a value there and every screen follows.

| Value | What it colours |
| --- | --- |
| `--color-paper` | the page and chat background |
| `--color-panel` | cards, lists, the message box, other people's bubbles |
| `--color-line` | borders and dividers |
| `--color-ink`, `--color-dim` | text, and quieter text |
| `--color-acc` | buttons, links, the send button |
| `--color-go` | "live" and "done" marks |
| `--font-mono`, `--font-sans` | names and labels, and what people say |

Your own bubble takes your colour (set by the connector in `state()`, `members.people[].color`), lightened.

A wolt's bubble, name and face share that wolt's colour, so chats and the members of a group can be told apart at a
glance. The colours are the `HUES` list in `lodge/src/Message.tsx`; a wolt gets one by its name, so it is the same in every
chat and on every screen. `WASH` beside it sets how light the bubbles are. Add or swap a colour there, and check it
lightened against the paper.

## One trap: messages are drawn in two layouts

`lodge/src/Message.tsx` draws a message in two ways. A lodge chat uses the first (`if (ctx.rows)`), on a phone and on a
computer. The second, further down, is the compact layout of other rooms. A change to how a bubble looks belongs in
both, or in a theme value both read. Check which one the person is looking at before saying it is done.

## Making it live

1. `cd lodge && npm run build` (type check and build; `node --test lodge/tests/*.test.mjs </dev/null` for the page tests).
2. Copy `dist/assets/*` into the installed connector's `dist/assets/` (add, do not delete), then replace its
   `dist/index.html`.
3. Open pages take the new page by themselves within a few seconds; nobody reloads. A page waits if someone is
   recording, typing or sending.

Keep the previous `index.html` so the change can be undone by putting it back.

## Before you change it

- Compare a new colour against the colour it sits on. Cream on cream reads as nothing.
- Change one thing, let the person look, then the next.
- If the change is for one person's taste and not a new default, say so: a default changes it for everyone.
