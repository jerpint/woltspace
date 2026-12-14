// The fence: what the page's source is measured by. A count may go down, never up (tests/fence.test.mjs holds them
// to fence.json). What each one means, and what to do instead, is in RULES.md.
//   npm run fence                       print the counts
//   npm run fence -- --where "<count>"  list where a source count comes from, file:line
//   npm run fence -- --write            record the counts (after bringing one down)
import { execFileSync } from "node:child_process";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const root = new URL("..", import.meta.url);
const walk = (dir) =>
  readdirSync(new URL(dir, root), { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(`${dir}${e.name}/`) : [`${dir}${e.name}`],
  );

// Drawn things keep their own colours: the map, the sprites, the sky. Everything else takes a token from index.css.
// These are paths: when a file moves, move its line here in the same change.
const ART = /^src\/(map\/|sprites\.ts$|lodgeArt\.ts$|Sky\.tsx$|LodgeScene\.tsx$|LodgeMap\.tsx$|WoltStrip\.tsx$)/;
// A size, a space or a layer written as a bare value (`w-[37px]`, `text-[13px]`, `z-[5]`). Not a state
// (`data-[state=open]:`), not a grid's tracks, not a value read from a token (`w-[var(--x)]`).
const SIZE =
  /(?<![\w-])-?(?:w|h|size|min-w|max-w|min-h|max-h|basis|p[xytrblse]?|m[xytrblse]?|gap(?:-[xy])?|space-[xy]|inset(?:-[xy])?|top|right|bottom|left|text|leading|tracking|rounded(?:-[a-z]{1,2})?|z|translate-[xy])-\[(?!var\()[^\]\s]+\]/g;
const COLOUR = /#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b|\b(?:rgba?|hsla?|oklch|oklab)\(/g;
const BIG = 20_000; // bytes: a file past this is doing more than one job

// Each source count: which files it looks in, and what it looks for. A count with `size` counts files, not matches.
const COUNTS = {
  "hand-written buttons": { in: (f) => f.endsWith(".tsx") && !f.startsWith("src/ui/"), find: /<button\b/g }, // the kit may hand-write: that is its job
  "hand-built dialogs": { in: (f) => f.endsWith(".tsx") && !f.startsWith("src/ui/"), find: /role="dialog"/g },
  "one-off sizes": { in: (f) => f.endsWith(".tsx"), find: SIZE },
  "raw colours": { in: (f) => /\.tsx?$/.test(f) && !ART.test(f), find: COLOUR },
  "calls outside the data files": {
    in: (f) => /\.tsx?$/.test(f) && !/^src\/(room|relay|tend|wolf)\.ts$/.test(f),
    find: /\bfetch\(/g,
  },
  [`files over ${BIG / 1000} KB`]: { in: (f) => /\.tsx?$/.test(f) && !ART.test(f), size: BIG },
};

const files = () =>
  walk("src/")
    .filter((f) => /\.tsx?$/.test(f))
    .map((name) => ({ name, text: readFileSync(new URL(name, root), "utf8") }));

// Where a count comes from: one "file:line  text" per match (or "file  bytes" for a size count).
export function where(name) {
  const c = COUNTS[name];
  if (!c) throw new Error(`no such count: ${name}. The counts: ${Object.keys(COUNTS).join(", ")}`);
  return files()
    .filter((f) => c.in(f.name))
    .flatMap((f) => {
      if (c.size) {
        const n = Buffer.byteLength(f.text);
        return n > c.size ? [`${f.name}  ${n} bytes`] : [];
      }
      return f.text
        .split("\n")
        .flatMap((line, i) => [...line.matchAll(c.find)].map((m) => `${f.name}:${i + 1}  ${m[0]}`));
    });
}

// The page's own source, counted by what is written in it.
export const source = () => Object.fromEntries(Object.keys(COUNTS).map((name) => [name, where(name).length]));

// What the linter and the formatter still object to: one count per rule, and the files not yet formatted.
export function tools() {
  const run = (...args) => {
    const bin = fileURLToPath(new URL("node_modules/.bin/biome", root));
    let out;
    try {
      out = execFileSync(bin, [...args, ".", "--reporter=json", "--max-diagnostics=none"], {
        cwd: fileURLToPath(root),
        stdio: ["ignore", "pipe", "ignore"],
        maxBuffer: 1 << 28,
      });
    } catch (e) {
      out = e.stdout;
    } // it exits non-zero when it finds something: the report is still on stdout
    return JSON.parse(String(out)).diagnostics;
  };
  const lint = {};
  for (const d of run("lint")) lint[d.category] = (lint[d.category] || 0) + 1;
  return {
    "files not formatted": run("format").filter((d) => d.category === "format").length,
    lint: Object.fromEntries(Object.entries(lint).sort()),
  };
}

export const measure = () => ({ ...source(), ...tools() });

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const at = process.argv.indexOf("--where");
  if (at > 0) console.log(where(process.argv[at + 1]).join("\n"));
  else {
    const now = measure();
    if (process.argv.includes("--write"))
      writeFileSync(new URL("fence.json", root), `${JSON.stringify(now, null, 2)}\n`);
    console.log(JSON.stringify(now, null, 2));
  }
}
