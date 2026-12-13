// The fence: what the page's source is measured by. Each number may go down, never up (tests/fence.test.mjs holds
// them to fence.json). `npm run fence` prints them; `npm run fence -- --write` records a lower count.
// What each one means, and what to do instead, is in RULES.md.
import { execFileSync } from "node:child_process";
import { readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const root = new URL("..", import.meta.url);
const walk = (dir) => readdirSync(new URL(dir, root), { withFileTypes: true }).flatMap((e) =>
  e.isDirectory() ? walk(`${dir}${e.name}/`) : [`${dir}${e.name}`]);
const count = (text, re) => (text.match(re) || []).length;

// Drawn things keep their own colours: the map, the sprites, the sky. Everything else takes a token from index.css.
const ART = /^src\/(map\/|sprites\.ts$|lodgeArt\.ts$|Sky\.tsx$|LodgeScene\.tsx$|LodgeMap\.tsx$|WoltStrip\.tsx$)/;

// The page's own source, counted by what is written in it.
export function source() {
  const files = walk("src/").filter((f) => /\.(tsx?|css)$/.test(f)).map((f) => ({ name: f, text: readFileSync(new URL(f, root), "utf8") }));
  const screens = files.filter((f) => f.name.endsWith(".tsx") && !f.name.startsWith("src/ui/"));  // the kit may hand-write: that is its job
  const code = files.filter((f) => /\.tsx?$/.test(f.name));
  const sum = (list, re) => list.reduce((n, f) => n + count(f.text, re), 0);
  return {
    "hand-written buttons": sum(screens, /<button\b/g),
    "hand-built dialogs": sum(screens, /role="dialog"/g),
    "one-off sizes": sum(code, /[a-z-]+-\[[^\]\s]+\]/g),
    "raw colours": sum(code.filter((f) => !ART.test(f.name)), /#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b/g),
    "inline styles": sum(code, /style=\{\{/g),
    "calls outside the data files": sum(code.filter((f) => !/^src\/(room|relay)\.ts$/.test(f.name)), /\bfetch\(/g),
    "biggest file (bytes)": Math.max(...code.map((f) => Buffer.byteLength(f.text))),
    "longest line": Math.max(...code.flatMap((f) => f.text.split("\n").map((l) => l.length))),
  };
}

// What the linter and the formatter still object to: one count per rule, and the files not yet formatted.
export function tools() {
  const run = (...args) => {
    const bin = fileURLToPath(new URL("node_modules/.bin/biome", root));
    let out;
    try { out = execFileSync(bin, [...args, ".", "--reporter=json", "--max-diagnostics=none"], { cwd: fileURLToPath(root), stdio: ["ignore", "pipe", "ignore"], maxBuffer: 1 << 28 }); }
    catch (e) { out = e.stdout; }  // it exits non-zero when it finds something: the report is still on stdout
    return JSON.parse(String(out)).diagnostics;
  };
  const lint = {};
  for (const d of run("lint")) lint[d.category] = (lint[d.category] || 0) + 1;
  return { "files not formatted": run("format").filter((d) => d.category === "format").length, lint: Object.fromEntries(Object.entries(lint).sort()) };
}

export const measure = () => ({ ...source(), ...tools() });

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const now = measure();
  if (process.argv.includes("--write")) writeFileSync(new URL("fence.json", root), `${JSON.stringify(now, null, 2)}\n`);
  console.log(JSON.stringify(now, null, 2));
}
