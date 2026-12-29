# ui: the phone's shared pieces

Start here before writing a new card, sheet or list. One look, used everywhere.

- **Tokens**: colours live in `index.css` `@theme` (`paper`, `panel`, `line`, `ink`, `dim`, `acc`, `go`). Use the
  Tailwind names (`bg-paper`, `text-dim`, `border-line`) or `var(--color-*)`, never a new hex for the same idea.
- **Motion**: `motionStyle.ts` holds the springs and timings; presses go through `Press` (Motion's `whileTap`,
  off with reduced motion). New motion: add a named value there, then use it.
- **Pieces** (`parts.tsx`): `Section` (caps heading + aside), `Chip` (pill), `Action` / `Actions` (the button row on a
  card), `Dot` + `DOT` (state colours: working, waiting, resting, awake, off), `Row` (a list line on a card, ruled),
  `MenuRow` (a flat line in a menu or a pick-list: a link with `href`, a button with `onClick`, plain otherwise).
- **Sheet** (`Sheet.tsx`): the bottom sheet that opens at half height (`size="tall"` for a long list or a form),
  follows your finger up to tall and down to close; a centred dialog on a wide screen (`width`, default 560). Leave
  `head` out for just the grabber. Swipe, scrim and the slide-out live here: don't hand-write another sheet.
- **Dialog** (`Dialog.tsx`): a box over the page that wants an answer. `kind="prompt"` is a short question rising
  from the bottom ("Send this?"); `kind="window"` is a small window in the middle (the invite); `kind="card"` is a card
  from the bottom on a phone and in the middle on a wide screen, whose whole box the caller draws (who reacted, message
  info; with `layer="context"`, over everything); `kind="full"` is the whole screen with no veil, drawn by the caller
  (the file viewer). Radix underneath: Tab
  stays inside, Escape and a tap outside close it, focus goes back where it came from. Give it a `label`, its width,
  and what goes in the box. Don't hand-write `role="dialog"`. (`Sheet` is the one you drag.)
- **Press** (`Press.tsx`): the one press feel, agreed with astre (motionStyle.ts `pressScale` + `spring`, off with
  reduced motion). A `motion.button` that passes everything through (props, ref, disabled, accessible name);
  `press="none"` for a button that must not move (a drag handle, a list row). `GentleButton` is now a thin wrapper over it, kept for its callers.
- **Buttons** (`Button.tsx`): the whole set. Pick one of these; do not write a new shape.
  - `Button` (words): `size` sm 36 / md 40 (the mono pill of a card's actions), `tool` (a 40px box in a row of
    tools: Restart · Logs), `lg` (the 44px box of a decision: Cancel / Send), `float` (the pill lifted off the page,
    the one button over a list). `tone` main (filled) / plain / quiet / warm / on.
  - `IconButton` (an icon alone; `label` is required and becomes its aria-label and tooltip): `size` xs 24 (a ✕ in a
    chip) / sm 32 / md 36 / lg 40 / xl 46 (the round send), `tone` plain / outline / accent, `round`.
  - `LinkButton` (words with no box: "Earlier sessions"): `tone` quiet / warm, `underline`.
  - All press with `Press`; a button moved from hand-written code that did not press before gets `press="none"`
    until the press is approved for it (`LinkButton` never presses).
- **Pill** (`Pill.tsx`): a pill you press (a filter, a hat, a choice), lit when `on`; `size` sm 26 / lg 36 (a choice in a form); presses with `Press`. `Chip` is the one that does nothing.
- **Switch** (`Switch.tsx`): two to four ways of seeing one thing (chat · terminal). One is always on; arrow keys move it.
- **What presses and what stays still**: buttons that do something (IconButton, Button, Pill, Action) press with `Press`. Switch segments and Tabs stay still on purpose: they choose a view, and the change of view is the feedback.
- **Tabs** (`Tabs.tsx`): a row of tabs inside a panel (Info · Pages · Files). Not dockview, which is for the desk's
  own tabs. Arrow keys move; optional `count`.
- **Face** (`Face.tsx`): a wolt's sprite or a person's avatar, round, pixel-crisp; `size` xs/sm/md/lg, optional
  `ring` colour and state dot. Pass the picture in (`woltFace` / `personAvatar`).
- **EngineIcon** (`EngineIcon.tsx`): an engine's own line icon, tinted with the text around it; an engine with none
  shows its emoji. Wherever an engine is named with a mark (a `Pill`'s `icon`), use this, not the emoji.
- **QuoteCard** (`QuoteCard.tsx`): a site page path and an optional quoted passage selected on it, clamped with a
  "Show more" toggle (or `compact`), optional `onOpenPage`, and an `IconButton` `onDismiss` for drafts.
- **The wolt card** (`Profile.tsx`) is built from these. Tap a wolt anywhere (map, strip, Home, Wolts, a face in a
  chat) and this one card opens.

## Not on the kit, on purpose

These look hand-written and are meant to stay so; moving them would change how they look:

- **The everyone strip's tiles** (`WoltStrip.tsx`): map art, not faces: 84px sprites standing on the ground line, a
  72px person, a status dot ringed in grass green. `Face` is for faces in lists and cards.
- **The voice recorder's buttons** (`Listening.tsx`): two 72px round buttons with drawn icons, part of the mic flow.
  No kit size is that big, and the recorder is not the place to restyle.
- **The chat list's tiny faces** (`Threads.tsx`): 20px faces overlapping in a row, framed in the panel colour, and
  inline busy faces; wrapping them in `Face` shifts the row's baseline.
- **Buttons drawn over art or in a wolt's own colours**: the map's buttons (`LodgeMap.tsx`, translucent so they read
  over the scene), the choices under a wolt's question (`Message.tsx`, tinted per wolt), the buttons on a wolt-written
  card (`Card.tsx`), a page tile and its overlay (`Page.tsx`), the quick-reaction bar (`React.tsx`, its own grow and
  shrink) and the hat grid (`HatShop.tsx`, fluid squares). Each is one of a kind; a kit shape would flatten it.
