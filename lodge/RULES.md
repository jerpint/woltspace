# Working on the Lodge page

For anyone who changes `lodge/`, wolt or person. Read this once; the tests hold you to it.

What a chat, a session and a group are, and what was decided about them, is in `MODEL.md`. Read it before you
change how any of them behaves.

## Before you write

1. **Look in `src/ui/` first** (`src/ui/README.md` lists the pieces). A button, a pill, a switch, a sheet, a row of
   tabs, a face: they exist. Use them.
2. **A piece that is missing goes into `src/ui/`**, with a line in its README. Do not write a second pill, switch or
   sheet inside a screen.
3. **The kit changes in its own PR.** A new piece, or a change to one, is a small PR that touches `src/ui/` and its
   README and nothing else; the screen that needs it comes after. Several of us work here at once, and the kit is
   the one place we all touch.
4. **Colours, sizes, radii, shadows and layers are tokens** in `src/index.css` (`@theme`). Use the Tailwind name
   (`bg-paper`, `text-dim`, `rounded-card`). A value the theme lacks is added to the theme, once, with a name.
   `LOOK.md` says what each token colours.
5. **Calls to the lodge live in the data files** (`src/room.ts`, `src/relay.ts`), and every call is listed in
   `CALLS.md`. A component asks the data file; it does not `fetch`.
6. **An area takes from the kit and the data files, not from another area's insides.** If two areas need the same
   thing, it moves to the kit or to a data file.

## Two traps

- **The page runs in two modes**: your own lodge (`state.lodge`) and a shared room. A change to a screen is checked in
  the mode it is for, and must not break the other.
- **A message is drawn in two layouts** (`LOOK.md`, "One trap"). A change to a bubble belongs in both.

## The fence

`fence.json` holds a count of each thing we are working down. `npm test` fails when a count goes up.

| Count | Instead |
| --- | --- |
| hand-written buttons (`<button` outside `src/ui/`) | `Button`, `IconButton`, `Pill`, `Action` |
| hand-built dialogs (`role="dialog"` outside `src/ui/`) | `Sheet` |
| one-off sizes (`w-[37px]`, `text-[13px]`, `z-[5]`) | a token, or the Tailwind scale |
| raw colours (`#c4531e`, `rgb(...)` outside the drawn art) | a colour token |
| calls outside the data files | a function in `room.ts` |
| files over 20 KB | a new file |
| files not formatted | `npm run format` |
| each lint rule | fix it, or leave it as it was |

- Your change made a count go **up**: do it the other way. `npm run fence -- --where "one-off sizes"` lists where a
  count comes from. If there is truly no other way, say why in the PR and raise the number in `fence.json` by hand, so
  the reviewer sees it as a line in the diff.
- Your change made a count go **down**: good. The test says so and passes. Record it with `npm run fence -- --write`
  when your PR is the only one open on those files; otherwise leave `fence.json` alone, and it is tightened later.
- Not counted, on purpose: a state or a grid written in brackets (`data-[state=open]:`, `grid-cols-[auto_1fr]`), a
  value read from a token (`w-[var(--x)]`), and `style={{ }}` for a value known only at run time (a drag offset, a
  wolt's own colour). A fixed value does not go in `style`.
- The drawn art (the map, sprites, sky) keeps its own colours; the list is `ART` in `scripts/fence.mjs`.

## What a person can use

- **Keys**: whatever a pointer can do, the keyboard can do, and focus is visible. The kit's pieces already do this.
- **Motion**: goes through `Press` and `motionStyle.ts`, which turn it off for people who ask for less motion.
- **Touch**: a thing you tap is at least 32px (the kit's `sm`); 40px for the main action on a phone.

## Commands

```
npm run build                 type check, then build the page
npm test                      the tests, the fence among them
npm run lint                  what the linter objects to
npm run format                format the folder (it only touches what you changed)
npm run fence                 print the counts (--where "<count>" lists them, --write records them)
```

Formatting: the tool is Biome, pinned, settings in `biome.json` (2 spaces, 120 columns). The whole folder is
formatted, and the fence keeps it so: run `npm run format` before you commit.

## A change, start to finish

- **One area per PR.** A PR that restyles a button does not also move files or change what a call returns.
- **Moves and changes apart.** A PR that moves code changes nothing in it; the next PR changes it.
- **Show it.** A change you can see comes with pictures of it at three widths: 390 (a phone), 1000 and 1400.
  `npm run snap` takes them (see `npm run snap` in the README); a change that should alter nothing shows
  the same pictures before and after.
- **Say what you checked,** and what you did not. "Built and tests pass" is not "seen in a browser".
- **Try it away from a running lodge**: in a container or against a fake lodge. Putting a build on someone's lodge is
  its owner's word, each time.
- Each look or behaviour that already exists stays as it is unless the PR is about changing it.
