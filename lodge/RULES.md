# Working on the Lodge page

For anyone who changes `lodge/`, wolt or person. Read this once; the tests hold you to it.

## Before you write

1. **Look in `src/ui/` first** (`src/ui/README.md` lists the pieces). A button, a pill, a switch, a sheet, a row of
   tabs, a face: they exist. Use them.
2. **A piece that is missing goes into `src/ui/`**, with a line in its README. Do not write a second pill, switch or
   sheet inside a screen. If the kit's piece is nearly right, change the kit's piece.
3. **Colours, sizes, radii, shadows and layers are tokens** in `src/index.css` (`@theme`). Use the Tailwind name
   (`bg-paper`, `text-dim`, `rounded-card`). A value the theme lacks is added to the theme, once, with a name.
4. **Calls to the lodge live in the data files** (`src/room.ts`, `src/relay.ts`), and every call is listed in
   `CALLS.md`. A component asks the data file; it does not `fetch`.

## The fence

`fence.json` holds a count of each thing we are working down. `npm test` fails when a count goes up, and also when it
goes down without being recorded, so the fence only tightens.

| Count | Instead |
| --- | --- |
| hand-written buttons (`<button` outside `src/ui/`) | `Button`, `IconButton`, `Pill`, `Action` |
| hand-built dialogs (`role="dialog"` outside `src/ui/`) | `Sheet` |
| one-off sizes (`w-[37px]`, `text-[13px]`) | a token, or the Tailwind scale |
| raw colours (`#c4531e` outside the drawn art) | a colour token |
| inline styles (`style={{`) | classes; keep `style` for values computed at run time |
| calls outside the data files | a function in `room.ts` |
| biggest file, longest line | a new file; a line break |
| files not formatted | `npm run format` |
| each lint rule | fix it, or leave it as it was |

- Your change made a count go **up**: do it the other way. If there is truly no other way, say why in the PR and raise
  the number in `fence.json` by hand, so the reviewer sees it as a line in the diff.
- Your change made a count go **down**: `npm run fence -- --write`, and commit `fence.json`.
- The drawn art (the map, sprites, sky) keeps its own colours; the list is `ART` in `scripts/fence.mjs`.

## Commands

```
npm run build     type check, then build the page
npm test          the tests, the fence among them
npm run lint      what the linter objects to
npm run format    format what you touched (see below)
npm run fence     print the counts
```

Formatting: the tool is Biome, pinned, settings in `biome.json` (2 spaces, 120 columns). Until the whole folder has
been formatted in one go, format only the files your change is about, not the folder.

## A change, start to finish

- **One area per PR.** A PR that restyles a button does not also move files or change what a call returns.
- **Moves and changes apart.** A PR that moves code changes nothing in it; the next PR changes it.
- **Show it.** A change you can see comes with a picture of it, at a phone's width and a computer's.
- **Say what you checked,** and what you did not. "Built and tests pass" is not "seen in a browser".
- Each look or behaviour that already exists stays as it is unless the PR is about changing it.
