# The Lodge page: how it is built

Read this before changing anything in `lodge/`. It says what the page is made of, why each library is here, and the
few rules that keep one look and one way of doing things. When a change adds a library, a token, a kit piece or a
rule, it updates this file in the same pull request.

## What it is made of

| Library | What it does here | Why this one |
|---|---|---|
| React 19 + TypeScript 7 | every screen | plain function components and hooks; no class components, no state library |
| Vite 8 | dev server and build | `npm run build` is `tsc --noEmit && vite build` |
| Tailwind CSS 4 | all styling, tokens in `src/index.css` `@theme` | utility classes next to the markup, one token file |
| `dockview-react` | the dock on a wide screen: tabs, drag to reorder, split, resize, saved layout | none of that is hand-written; a tab is a hollow frame that anything can fill |
| `cmdk` | the ⌘K palette in the dock | filtering, keys, focus and screen-reader names come with it |
| `motion` | the press feel and message hand-off | springs with reduced-motion support; tuned in one file, `src/motionStyle.ts` |
| `@radix-ui/react-popover` | the dock's popovers; use it for any new popover | focus handling and placement done properly |
| `lucide-react` | icons | one icon set |
| `pixi.js` + `pixi-viewport` | the lodge map | a canvas scene with pan and zoom |
| `pdfjs-dist` | PDF files opened in a chat | loaded only when a PDF is opened |

Rules for adding one:

- Prefer a maintained library to hand-written behaviour for anything with real depth (drag and drop, virtual lists,
  focus traps, gestures). Hand-write only what is small and ours, and say why in the pull request.
- One library per job. Do not add a second thing that overlaps one already here (for example a second panel or
  split library beside dockview).
- Load heavy pieces lazily (`lazy(() => import(...))`), as the dock and the PDF viewer are.
- No terminal emulator in the page: a wolt's terminal is the lodge's own page, framed or linked.
- Several versions are pinned exactly in `package.json` (dockview, cmdk, the popover, pdf.js). That is on purpose:
  bump one deliberately, in its own change, and look at the screens that use it.

## Layouts

`src/App.tsx` picks one layout. Nothing else decides this. A piece may adapt to the width it is given (the sheet
becomes a centred dialog on a wide screen), but it never picks the layout.

| When | Layout |
|---|---|
| the address has `#page=ID` | that page alone, any width |
| 1100px or wider | the dock (`src/Dock.tsx`): chat list, tabs, a side per chat |
| 900 to 1099px | rail, chat list, chat tabs, one chat; what a wolt shows opens as a sheet |
| under 900px | the phone: list or chat, one at a time; sheets; the menu; the map as an overlay |

The page only serves a lodge: one owner and their wolts. There is no shared-room mode.

### Where things open

`src/opener.ts` decides where a chat, a page a wolt sent, its site, its terminal or the lodge map opens: `place(surface,
facts)` takes the layout and where the ask came from (a tap in a chat, the tray, the map, ⌘K, a `/` command, a card,
the chat list) and answers with one place: a dock tab, the dock chat's side, the terminal framed as its chat's other
face, the chat pane, a popup over the map, the tray sheet, an overlay, or a browser tab of its own. Each place has one
close rule (`closeOf`). `tests/opener.test.mjs` holds the whole table: read it before changing where something opens,
and change it there first. The same file holds the one terminal rule (`terminalFor`: the link for the chat's current
session, at https, framed only at the lodge's own address) and the one memory of what each chat's side or tray shows
(`lodge-side`; until it is first written it reads the older `lodge-dock-side-at`, `lodge-dock-side-off` and
`lodge-tray-off`). `src/side.ts` holds that memory for the page: the dock's chat tabs and the tray read it with
`useSide(thread)` and change it with `setSide`, so both widths agree and a reload keeps it. The tray itself is one
state in `App.tsx`, `{ on, at }`, put away when the dock comes up. The layout widths come from `DOCK_MIN` and
`MEDIUM_MIN` there too.

The screens are being moved onto it one kind at a time; until a kind is moved, its old path in `App.tsx` and
`Dock.tsx` still decides. Moved so far: the terminal (`/terminal`, ⌘K, the dock chat's chat/terminal switch, the map
popup, the session sheet's link); `TerminalFrame` and `FaceSwitch` in `Dock.tsx` are its one frame and one switch.
Pages and sites too: a page tapped in any chat, ⌘K's pages and sites, a wolt's site from the chat list, and `/site`
all go through one `open(surface, from)`: `openHere` in `App.tsx`, which opens a browser tab itself and hands the
dock's own places (tabs, a chat's side, the terminal face) to the dock's `open`. A dock chat tab registers its side
with the dock, so the side is opened like anything else. `siteFor` in `App.tsx` is the one choice of how a site is
drawn: live from the lodge's address when the page may frame it (`TrustedSite`), else sealed (`SiteView`).
A chat's body is one `ChatView` (in `App.tsx`, beside `Feed`): its messages, or its terminal when that face is on. The
dock's chat tab, the dock map's popup and the phone's chat sheet all draw it; each keeps its own header and message
box. A wolt tapped on the phone's map opens its chat where `place()` says (a popup over the map).

## Talking to the lodge

- `src/room.ts` is the one door: `useRoom()` for state and messages, `send()` / `say()` for requests, on top of
  `call()` in `src/relay.ts`, which knows how the page reaches its lodge. New code goes through these. Some older
  components still call `fetch()` directly; they are being moved, so do not copy them.
- Sending is safe to repeat: every message carries a client id (`cid`) and the room answers with the first copy.
- What must survive a reload goes in `localStorage`, read through a `try`, with a sane default when it is missing
  or malformed. Name a new key `lodge-<thing>` (lower case, hyphens). Older keys with other spellings keep their
  names, so nobody loses what they saved. Nothing that matters for delivery lives only on the device.

## Look: tokens

Colours, type sizes, radii, shadows and layers are named in `src/index.css` `@theme` and used through Tailwind
(`bg-paper`, `text-dim`, `border-line`). Do not write a new hex, pixel size or z-index for an idea that already has
a name; add a token when a new idea appears. Colours that are data stay literal: a wolt's or a thread's own colour,
sprites, the map and sky art.

Values live in `src/index.css`; each token there has a one-line note. Use a token as a Tailwind class
(`bg-wash`, `text-ui`, `rounded-sheet`, `shadow-dialog`, `z-sheet`), or as `var(--color-x)` in inline styles and CSS.

| Group | Tokens | For |
|---|---|---|
| Base colours | `paper` `panel` `line` `ink` `dim` `acc` `go` | page, cards, borders, text, quiet text, accent, ok |
| Surfaces | `chrome` `chrome-raised` `pane-head` `home` `sidebar` `strip` `well` `pdf` `stripe` `highlight` | tab strips, dock pane header, lodge home, chat list, everyone strip, segmented track, PDF backdrop, table rows, highlighted row |
| See-through surfaces | `paper-hover` `paper-glass` `paper-glass-strong` `panel-glass` `map-chip` `map-button` `map-label` `bubble-glass` `sidebar-row-hover` `sidebar-button-hover` | hovers, frosted pills, sheet over a page, labels and buttons over the map, light bubbles |
| Ink | `ink-soft` `ink-mid` `ink-bubble` `ink-tinted-code` | secondary text, code-ish text, text on light and tinted bubbles |
| Lines | `line-strong` `line-deep` | borders on chrome |
| Accent tints | `acc-soft` `acc-selected` `acc-tab` `acc-mine` | soft fill, selected row, current chat tab, your own reaction |
| States | `working` `working-ink` `online` `waiting` `waiting-ink` `waiting-label` `waiting-line` `resting` `state-waiting` `state-resting` `state-off` | a wolt working / waiting on you / resting, someone online, Face state dots |
| Misc colours | `person-chip` `rail` `rail-ink` `rail-hover` `rail-on` `terminal` `viewer` `viewer-button` `photo-badge` | picked person, the dark rail, terminal background, image viewer, label over a picture |
| Derived from ink / acc | `wash-faint` `wash` `wash-mid` `wash-strong` `bubble-line` `line-faint` `scrim-light` `scrim` `scrim-deep` `acc-wash` `acc-tint` `acc-select` `acc-drop` `acc-edge` | hovers and presses, faint lines, the scrims behind palette / sheets / dialogs, accent washes and drop targets. Computed from `ink` / `acc` with `color-mix` (the `@supports` block under `@theme`; the hex in `@theme` is the same colour for older browsers), so they follow a change of `ink` or `acc` |
| Type (font size only) | `micro` 9.5 · `tag` 10 · `label` 10.5 · `meta` 11 · `caption` 11.5 · `small` 12 · `note` 12.5 · `ui` 13 · `ui-lg` 13.5 · `body` 14 · `chat` 14.5 · `reading` 15 · `lead` 16 · `title` 17 · `heading` 18 (px) | `text-meta` sets the size only, like `text-[11px]`; Tailwind's `text-xs`/`text-sm` also set a line height |
| Radius | `chip` `badge` `control` `tile` `field` `bubble-sm` `card` `frame` `sheet` `pane` (5 to 22px) | next to Tailwind's `rounded-md` … `rounded-full`, which stay |
| Shadows | `hairline` `seg` `card` `raise` `pop` `float` `menu` `drawer` `sheet` `dock-float` `lift` `palette` `dialog` | from a 1px edge to a dialog's deep shadow |
| Layers (`z-*`) | `page` `overlay` `sheet` `menu` `menu-panel` `menu-button` `popover` `palette-scrim` `palette` `dialog` `modal` `viewer` `context` | the page-wide stack, bottom to top. Stacking inside one component keeps small numbers (`z-10`, `z-[1]`) |

Rules:
- A token name is never both a colour and a font size, or a colour and a shadow (`text-x` and `shadow-x` would be
  ambiguous); `tests/theme.test.mjs` checks this and duplicate names.
- Name a token by what it is for, not by its value, so it still reads right when a theme changes the value.
- The preset themes are in `src/themes.css` (picked in `src/themes.ts`): each has a light and a dark block over the same
  token names, and `tests/themes.test.mjs` holds them to the contrast pairs.
- `public/theme-tokens.json` lists the tokens a theme may change (colours, type sizes, radii; not layers, shadows or
  fonts), with their kind, bounds and default. After adding or changing a token run `node scripts/theme-tokens.mjs`;
  `tests/theme.test.mjs` fails while the list is out of date.
- Literal on purpose: per-wolt and per-thread colours (`HUES`, `COLORS`, a person's colour), colour maths in code
  (`mix(color, "#ffffff", k)`), drawings (the working rainbow, inline SVG, sprites, map, sky, scene, `LiveWolt.css`
  moods), and one-offs that are not a family yet (a few greys, one-off shadows, emoji and display font sizes).

## Look: the kit

**Before you change anything here, read `RULES.md`**: what to reach for, and the counts the tests hold (`fence.json`).

Shared pieces live in `src/ui/`; `src/ui/README.md` describes each one. Start there before writing a sheet, a
button, a pill, a switch, a tab row or a face.

- `Press`: the one press feel (a small spring shrink, off with reduced motion). `press="none"` for a button that
  must not move. `GentleButton` is a thin wrapper over it.
- `IconButton`: an icon alone, with a required `label`. Sizes `sm` 32, `md` 36, `lg` 40; tones `plain`, `outline`,
  `accent`.
- `Button`: words. Tones `main` (filled), `plain`, `quiet`, `warm`, `on`; sizes `sm` and `md` (the mono pill of a
  card's actions), `lg` (the big button of a decision: Cancel / Send).
- `Pill`: a pill you press, lit when `on`. `Chip` (in `parts`) is the one that does nothing.
- `Switch`: two to four ways of seeing one thing (chat · terminal); arrow keys move it.
- `Tabs`: a row of tabs inside a panel; arrow keys, an optional `count`.
- `Face`: a wolt's or a person's picture, sizes `xs` to `lg`, framed only with a `ring`.
- `Sheet`: the one bottom sheet, a centred dialog on a wide screen. Sizes `half` (the default), `tall` and `fit`
  (as tall as its content); `bare` when the sheet brings its own header and scroller. Do not hand-write another.
  `still` (no drag, no slide-out) exists only until the phone behaviour of the sheets is unified.
- Buttons that do something press; a switch and a tab row stay still on purpose: the change of view is the feedback.
- Motion values are named in `src/motionStyle.ts`. Motion never carries meaning on its own, and everything works
  with reduced motion.

Moving hand-written code onto the kit: match exactly, or leave it and list it. A piece that needs a size, tone or
behaviour the kit doesn't have stays as it is until a change is agreed, and goes in `src/ui/README.md`'s "Not on the
kit, on purpose". A move that changes what people see is its own PR, with before and after pictures.

## Behaviour and look stay apart

A change to the look must not be able to break sending, sign-in, history or notifications. Keep delivery state out
of animation callbacks, and keep anything a theme may override to colours, type, radii and shadows.

## Tests

    cd web
    npm ci
    npm run build
    npm test

- `npm test` runs the `node:test` suite; `jsdom` supplies a disposable DOM for the React component tests, and Vite loads the existing TSX source.
- The component and App test files each start a Vite server; the App test loads the real screen and can take several seconds.
- `tests/*.test.mjs` include `node:test` logic tests. Put logic worth testing in a plain module and test it there.
- A change that should not alter what people see says how that was checked: build the branch and its base, serve
  both with the same made-up lodge state, and compare screenshots at phone, medium and wide widths.
- `npm run smoke` builds to a temporary directory and drives the phone layout in headless Chromium against the
  synthetic server in `tests/smoke/mock.mjs`. It needs the browser matching the pinned Playwright version. Install the smoke-only dependencies once
  with `npm ci --prefix tests/smoke`, then use `(cd tests/smoke && npx playwright install chromium)` or the
  matching Playwright container image. Playwright is separate so the normal `npm ci` does not install it. It uses only loopback and blocks
  external browser requests. It does not need a running lodge.
- `npm run snap` takes pictures: it builds to a temporary directory, serves the page from the same made-up lodge
  (five wolts, a group chat, one wolt waiting on you and one working, and a message of each kind the page draws —
  reply, reaction, page card, file, long message, code block, table), and saves each screen at 390, 1000 and 1400
  wide into `.snaps/` (not committed), skipping a width a screen does not exist at (the command menu, say, is a desk
  thing only). `-- --only chat` takes the screens with "chat" in their name; `-- --out DIR` saves elsewhere. The
  clock, the place and chance are fixed, so two runs in one place give the same pictures, byte for byte — with one
  known exception: a native `<select>`'s own text can come out with a few pixels of antialiasing noise, which is the
  kind of thing a PR's own screenshot diff already tolerates. The lodge map and a message's "Info" action are left
  out: opening either did not come out reliably under Playwright here (opening the map full screen outright hangs
  the browser — the same map embedded on the medium-width home screen renders fine, so it is specific to that full-
  screen open, not Pixi/WebGL itself). A new screen is one entry in `SCREENS` in
  `tests/smoke/snap.mjs`. Fonts differ between machines: for a PR, take the before and the after in the Playwright
  container that matches the pinned version (`mcr.microsoft.com/playwright:v<version>-noble`), and compare only
  pictures taken there.
- A test never writes to a real lodge: no sending, no session changes, no saved pages.

## The built page

`dist/` at the top of the repo is the built page the installer ships. Feature pull requests leave it alone; it is
rebuilt in the change that cuts a release, from the commit being released.

A trial on a running lodge is not a release: build locally and copy the build into that lodge's served folder, after
backing up what was there. It never touches `dist/` in the repo.
